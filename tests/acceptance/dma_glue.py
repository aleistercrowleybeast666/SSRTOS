"""Optional syntax-level correspondence checks of the ARM supervisor projection."""
from importlib.metadata import version
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from port_static import Violation, require
from port_static.source import Trees, attrs, field, item, number, single, walk


DRIVER = "arch/arm/driver.rs"
APPS = "arch/arm/apps.rs"
MPU = "arch/arm/mpu.rs"
RUNTIME = "arch/arm/runtime.rs"
DMA_CFG = "#[cfg(ss_dma)]"
TRANSFERS = "#[cfg(any(ss_dma,ss_sd_read,ss_media,ss_bus,ss_uart_rx,ss_adc_step,ss_own_can,ss_own_tim))]"


def tokens(n):
    if n.type in ("line_comment", "block_comment"):
        return ""
    if not n.child_count:
        return n.text.decode("utf-8")
    return "".join(map(tokens, n.children)).replace(",)", ")").replace(",}", "}")


def statements(fn):
    return [n for n in field(fn, "body").named_children
            if n.type not in ("attribute_item", "line_comment", "block_comment")]


def direct(fn):
    return [tokens(n) for n in statements(fn)]


def when(fn, test):
    return single((branch for branch in walk(fn, "if_expression")
                   if tokens(field(branch, "condition")) == test), test)


def interface(tree):
    src = tree(DRIVER)
    dispatch = item(src, "driver_call")
    require("letcaller=u16::from(THREADS[self.actual].app);" in direct(dispatch), "DMA caller")
    cases = {tokens(field(n, "pattern")): tokens(n).rstrip(",") for n in walk(dispatch, "match_arm")}
    require(cases["96"] == DMA_CFG + "96=>returnself.transmit(frame,device,basusize,c,d)", "DMA submit ABI")
    require(cases["97"] == DMA_CFG +
            "97=>{returnOk(self.driver.tx.take(&GRANTS,caller,self.actualasu8,device)?asu32)}", "DMA take ABI")
    sender = item(src, "transmit")
    request = single(walk(sender, "struct_expression"), "DMA request")
    require(tokens(request) == "ss_driver::dma::Send{owner:u16::from(app),device,thread:idasu8,bytes:len,timeout}",
            "DMA transfer identity")
    submit = single((n for n in walk(sender, "call_expression")
                     if tokens(field(n, "function")) == "self.driver.tx.submit"), "tx.submit")
    args = field(submit, "arguments").named_children
    require(submit.parent.type == "try_expression" and len(args) == 6 and
            list(map(tokens, args[:5])) == ["&mutself.driver.manager", "&GRANTS", "send", "self.core.now()",
                                            "||backend().dma_idle()"], "DMA submit operands")
    stage = args[5]
    require(stage.type == "closure_expression" and
            [tokens(field(n, "function")) for n in walk(stage, "call_expression")][-3:] ==
            ["core::ptr::copy_nonoverlapping", "backend().dma_start", "backend"], "staging closure")


def completion(tree):
    src = tree(DRIVER)
    done = direct(item(src, "finish_dma"))
    require(done == [
        "self.driver.tx.complete(&mutself.driver.manager,token,status,||backend().dma_stop(),release_lease)?;",
        "ifletOk(slot)=self.note(token.threadasusize){"
        "self.notes[slot].send(&mutself.core,token.thread,1<<31)?;schedule();}", "Ok(())"],
        "complete must succeed before notification")
    irq = when(item(src, "ss_platform_irq"), "irq==Board::<Io>::DMA_IRQ")
    require(attrs(irq.parent) == [DMA_CFG] and tokens(field(irq, "consequence")) ==
            "{letticket=rt.driver.tx.active();iflet(Some(token),Some(result))=(ticket,backend().dma_irq()){"
            "ifrt.finish_dma(token,result.err().unwrap_or(SsResult::Ok)).is_err(){fatal(0x803);}}return;}",
            "IRQ ticket, peripheral status and stop failure")
    require(direct(item(src, "dma_tick")) == [
        "ifletSome(t)=self.driver.tx.active(){ifself.driver.manager.expired(t,self.core.now())==Ok(true)"
        "&&self.finish_dma(t,SsResult::Timeout).is_err(){fatal(0x802);}}"], "timeout result propagation")


def cancellation(tree):
    src = tree(DRIVER)
    cancel = item(src, "cancel_transfers")
    guarded = single((n for n in statements(cancel) if attrs(n) == [DMA_CFG]), "DMA cancel branch")
    require(tokens(guarded) == "{result=result.and(self.driver.tx.cancel(&mutself.driver.manager,"
            "u16::from(owner),thread,||backend().dma_stop(),release_lease));"
            "ifself.dma_pending(owner,thread){result=result.and(Err(SsResult::Busy));}}", "scoped cancellation")
    require(direct(cancel)[-3:] == ["result?;", "ifself.transfers_pending(owner,thread){returnErr(SsResult::Busy);}",
                                     "Ok(())"], "unresolved cancellation")
    require(direct(item(src, "transfers_pending"))[-1] == "self.driver.manager.busy(id,thread)",
            "missing Manager reservation")
    require(direct(item(src, "dma_pending")) == ["self.driver.tx.pending(&self.driver.manager,"
            "u16::from(owner),thread,||{backend().dma_idle()})"], "missing idle readback")


def cleanup(tree):
    src = tree(APPS)
    stop = statements(item(src, "stop_resources"))
    require(attrs(stop[0]) == [TRANSFERS] and list(map(tokens, stop[:2])) ==
            ["self.cancel_transfers(app,None)?;", "self.remove_threads(app)?;"], "cleanup order")
    remove = item(src, "remove_threads")
    clear = when(remove, "t.notify!=NONE")
    require(tokens(field(clear, "consequence")) == "{self.notes[t.notifyasusize]=Notification::new();}",
            "notification reset")
    require(tokens(when(remove, "t.app!=app")) == "ift.app!=app{continue;}", "peer thread scope")
    samples = {tokens(n) for n in walk(item(src, "recovery_hazards"), "field_initializer")}
    require({DMA_CFG + "dma_active:self.dma_pending(_app,None)",
             TRANSFERS + "transaction_open:self.transfers_pending(_app,None)",
             "shared_commit:ports||services"} <= samples, "fresh cleanup hazards")
    restore = direct(item(src, "initialize_application"))
    require(restore.index("MEMORY[index].restore();") < restore.index("self.apps.life[index].initialized()?;"),
            "application generation published before restore")


def supervisor(tree):
    body = direct(item(tree(APPS), "finish_control"))
    require(body[-4:] == [
        "ifaction==Action::Start{lethazards=self.recovery_hazards(app);"
        "self.apps.life[index].begin(action,hazards)?;}else{self.apps.life[index].begin_managed(action)?;}",
        "ifmatches!(action,Action::Stop|Action::Restart){self.stop_resources(app)?;"
        "lethazards=self.recovery_hazards(app);self.apps.life[index].cleaned(action==Action::Restart,hazards)?;}",
        "ifself.apps.life[index].phase()==Phase::Starting{self.initialize_application(app)?;}", "Ok(())"],
        "supervisor must resample before restoring")
    runtime = tree(RUNTIME)
    require(number(field(item(runtime, "RESTART_LIMIT", "const_item"), "value")) == 2, "restart limit")
    require(direct(item(tree(MPU), "quarantine")) == [
        "letretry=self.apps.life[app].fault(RESTART_LIMIT)&&REGIONS[app].restart;",
        "self.apps.pending=Some((appasu8,ifretry{Action::Restart}else{Action::Stop}));"], "fault policy")
    candidate = direct(item(runtime, "candidate"))
    require(candidate.index("ifself.finish_control().is_err(){fatal(0x510);}") <
            candidate.index("letallowed=self.apps.eligible();"), "quarantine before eligibility")


def controls(tree):
    faults = [
        (DRIVER, interface, ".take(&GRANTS, caller, self.actual as u8, device)?",
         ".take(&GRANTS, caller, 0, device)?", "DMA take ABI"),
        (DRIVER, completion, "release_lease,\n        )?;", "release_lease,\n        ).ok();",
         "complete must succeed"),
        (DRIVER, cancellation, "self.driver.manager.busy(id, thread)", "false", "Manager reservation"),
        (APPS, cleanup, "self.cancel_transfers(app, None)?;", "self.cancel_transfers(app, None).ok();",
         "cleanup order"),
        (APPS, supervisor, "self.stop_resources(app)?;", "self.stop_resources(app).ok();", "supervisor"),
        (MPU, supervisor, ".fault(RESTART_LIMIT)", ".fault(255)", "fault policy"),
    ]
    for path, test, original, faulty, reason in faults:
        saved = tree.cache[path]
        body = saved.root_node.text.decode("utf-8").replace("\r\n", "\n")
        require(body.count(original) == 1, f"fixture mismatch: {reason}")
        # Replace only an in-memory syntax tree. The mutated code is never built.
        mutated = tree.parser.parse(body.replace(original, faulty).encode("utf-8"))
        require(not mutated.root_node.has_error, f"bad test input: {reason}")
        tree.cache[path] = mutated
        try:
            test(tree)
        except Violation as error:
            require(reason in str(error), f"unexpected control failure: {error}")
        else:
            raise Violation(f"missed {reason}")
        finally:
            tree.cache[path] = saved
    return len(faults)


def check():
    tree = Trees(ROOT)
    groups = [interface, completion, cancellation, cleanup, supervisor]
    for check_group in groups:
        check_group(tree)
    return {"status": "PASS", "scope": "selected Rust syntax and call ordering, not execution",
            "groups": [fn.__name__ for fn in groups], "negative_controls": controls(tree),
            "parser": {name: version(name) for name in ("tree-sitter", "tree-sitter-rust")}}
