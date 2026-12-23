"""CAN optional image regression. No external traffic, no device access."""
import argparse
from pathlib import Path

from arm_fixture import ROOT, build, command, device_source, policy, suite

RUST = """#![no_std]
include!(env!("SS_APP_CONFIG"));
use ss::{Result,driver::{CanFrame,CanTxState,CAN_EXTENDED,CAN_FD,CAN_BRS}};
fn echo()->Result{
    let bus=HANDLE_FDCAN1;
    let frame=CanFrame::new(CAN_EXTENDED|0x12345,CAN_FD|CAN_BRS,&[0x55;64])?;
    let token=bus.can_submit_try(frame,8)?;
    for _ in 0..16 {
        let result=bus.can_status(token)?;
        if result.state==CanTxState::SENT {
            let rx=bus.can_read_try(1)?;
            return if rx.bytes()==frame.bytes() && rx.id==frame.id {Ok(())}else{Err(ss::Error::IO)};
        }
        if result.state.terminal(){return Err(ss::Error::IO)}
        ss::sleep(1)?;
    }
    bus.can_cancel(token)
}
#[no_mangle]
pub extern "C" fn Client_Run(){
    if echo().is_err() && HANDLE_FDCAN1.can_diagnostics().is_ok(){let _=HANDLE_FDCAN1.can_recover();}
}
"""


def fixture(board,protected):
    example=ROOT/"examples/can_tickets"
    system=(example/"system.toml").read_text("utf8")
    hw=(example/"hardware.toml").read_text("utf8")
    c=(example/"echo.c").read_text("utf8")
    grants=system.split("permissions = [\n")[1].rsplit("]",1)[0]
    if board=="f407" and not protected:
        return {"system.toml":system,"echo.c":c,"hardware.toml":hw}
    if board!="f407":
        hw=device_source(board)+"""
[[devices]]
name = "FDCAN1"
settings = { init=1, external=0, tx_mode=1, rx_id=0x123, rx2_id=0x80012345, fd=1, brs=1, data_bitrate=2000000 }
"""
        grants=grants.replace("CAN1","FDCAN1")
    if board=="g474" or protected and board=="f407":
        hw=hw.replace("tx_mode=1","tx_mode=2, retry_limit=2")
    if not protected and board=="h743":
        hw=hw.replace("tx_mode=1","tx_mode=0")
    code="echo.c" if board=="f407" else "echo.rs"
    return {"system.toml":policy("bench_can",code,grants,protected), "hardware.toml":hw,
            code:c.replace("Echo_Run","Client_Run") if board=="f407" else RUST}


def one(path,key):
    board,mode=key.split("_")
    files=fixture(board,mode=="protected")
    negative=[("system.toml","exclusive = true","exclusive = false","exclusive"),
              ("system.toml","last = 0x80012345","last = 0x80012344","nonempty"),
              ("hardware.toml","rx_id=0x123","rx_id=0x127","cover every accepted"),
              ("hardware.toml","external=0","external=3","CAN"),
              ("hardware.toml","external=0","timeout_ticks=0, external=0","timeout_ticks"),
              ("hardware.toml","tx_mode=1","tx_mode=1, retry_limit=3","retry_limit")]
    if key=="h743_protected":
        path.mkdir()
        for name,text in files.items():
            (path/name).write_text(text,"utf8")
        for name,old,new,error in negative:
            (path/name).write_text(files[name].replace(old,new),"utf8")
            command("validate",path,reject=error)
            (path/name).write_text(files[name],"utf8")
    return build(path,files,("CAN_PLAN",range(0,64,4),"CAN controller policy or timing mismatch") if key=="f407_standard" else None,
                 record=key=="g474_protected")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    args=parser.parse_args()
    suite(["f407_standard","g474_protected","f407_protected","h743_protected","g474_standard","h743_standard"],one,args.out,3)
