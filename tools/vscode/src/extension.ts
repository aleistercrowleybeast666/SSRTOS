import * as vscode from 'vscode'
import * as path from 'node:path'
import { Data, fail, Runner, toolArguments, requireTrust, Result } from './runner'
import { Projects, requireSaved, fromFile } from './projects'
import { registerLanguage, Checks } from './language'
import { Editor } from './panel'

export function activate(ctx: vscode.ExtensionContext) {
  registerLanguage(ctx)
  const out = vscode.window.createOutputChannel('SSRTOS')
  const runner = new Runner(out)
  const checks = new Checks(runner)
  const projects = new Projects(runner)
  const editors = new Set<Editor>()
  const status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 35)
  status.command = 'ssrtos.open'
  const refresh = () => {
    const uri = vscode.window.activeTextEditor?.document.uri
    const dir = vscode.workspace.isTrusted ? fromFile(uri) || projects.current : undefined
    if (!dir) {
      status.hide()
      return
    }
    status.text = '$(circuit-board) SSRTOS · ' + path.basename(dir)
    status.tooltip = '打开 SSRTOS 配置工作台\n' + dir
    status.show()
  }
  function show(dir?: string, page = 'structure') {
    let editor = [...editors].find((item) => item.matches(dir))
    if (editor) editor.show(page)
    else {
      const created: Editor = new Editor(ctx, projects, checks, dir, page, () => editors.delete(created))
      editors.add(created)
      editor = created
    }
    return editor.configuration
  }
  async function execute(action: string, uri?: vscode.Uri) {
    requireTrust()
    if (action === 'cancel') {
      runner.cancel()
      for (const editor of editors) editor.cancel()
      return
    }
    if (action === 'doctor') {
      const result = await runner.data(['doctor'])
      out.appendLine(JSON.stringify(result, null, 2))
      out.show(true)
      return result
    }
    if (action === 'new') {
      const dir = await projects.create()
      if (dir) show(dir)
      return dir
    }
    const dir = await projects.choose(uri, action === 'select')
    if (!dir) return
    if (action === 'select') return dir
    const pages: Record<string, string> = {
      open: 'structure',
      connections: 'connections',
      drivers: 'drivers',
      importIoc: 'pcb',
      debug: 'debug',
      monitor: 'debug',
      flash: 'debug',
      identify: 'dap',
    }
    if (pages[action]) {
      if (['flash', 'debug', 'monitor', 'identify'].includes(action)) {
        const adapter =
          action === 'identify'
            ? 'cmsis-dap'
            : ([...editors].find((e) => e.matches(dir))?.adapter ?? 'stlink')
        const plan = await runner.data(
          action === 'monitor' ? [action, dir] : [action, dir, '--adapter', adapter],
        )
        out.appendLine('硬件预演\n' + JSON.stringify(plan, null, 2))
        show(dir, pages[action])
        return plan
      }
      return show(dir, pages[action])
    }
    requireSaved(dir)
    if ([...editors].some((item) => item.matches(dir) && item.configuration.dirty)) {
      throw new Error('SSStudio 有未保存的草稿。请先在工作台保存或重载。')
    }
    const snapshot = await runner.data(['editor', dir])
    const args = toolArguments(action, dir, {})
    out.appendLine('ss ' + args.join(' '))
    const reply = await vscode.window.withProgress(
      {
        location: vscode.ProgressLocation.Notification,
        title: 'SSRTOS · ' + action,
        cancellable: true,
      },
      async (_progress, token) => {
        const stop = token.onCancellationRequested(() => runner.cancel())
        try {
          return await runner.run(args)
        } catch (error) {
          return fail(error)
        } finally {
          stop.dispose()
        }
      },
    )
    checks.publish(dir, reply.diagnostic)
    const reflect = (result?: Data, failure?: Result) => {
      for (const editor of editors) {
        if (editor.matches(dir)) editor.reflect(action, snapshot.revision, result, failure)
      }
    }
    const updatesEvidence =
      action.startsWith('realtime') ||
      ['verify', 'report', 'build', 'test', 'impact', 'analyze'].includes(action)
    if (!reply.ok) {
      if (updatesEvidence) reflect(undefined, reply)
      if (reply.verification) out.appendLine(JSON.stringify(reply.verification, null, 2))
      throw new Error(reply.message ?? 'SSRTOS 命令失败')
    }
    const data = reply.data
    if (updatesEvidence) {
      try {
        if ((await runner.data(['editor', dir])).revision !== snapshot.revision)
          throw new Error('验证期间配置有变化。请重新载入并检查。')
      } catch (error) {
        reflect(undefined, fail(error))
        throw error
      }
    }
    if (action === 'validate') out.appendLine('配置有效 · ' + data.system.name)
    else if (action !== 'report') out.appendLine(JSON.stringify(data, null, 2))
    if (action === 'report') {
      reflect(data)
      const uri = vscode.Uri.file(path.join(dir, '.ss', 'build', 'report.md'))
      await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(uri), {
        preview: true,
      })
    } else if (
      action.startsWith('realtime') ||
      action === 'analyze' ||
      action === 'verify' ||
      action === 'impact'
    ) {
      out.show(true)
      show(dir, action === 'analyze' ? 'analysis' : 'verify')
      reflect(data)
    } else if (action === 'build' || action === 'test' || action === 'generate') {
      if (action !== 'generate') reflect(data)
      out.show(true)
      void vscode.window.showInformationMessage(
        'SSRTOS · ' +
          (data.mode || data.status || '生成完成') +
          (action === 'generate' ? '' : ' · 构建检查 ' + (data.verification?.status ?? 'UNKNOWN')) +
          ' · ' +
          (data.elf || data.output),
      )
    } else {
      void vscode.window.showInformationMessage('SSRTOS · 配置有效')
    }
    return data
  }
  for (const item of ctx.extension.packageJSON.contributes.commands as Data[]) {
    ctx.subscriptions.push(
      vscode.commands.registerCommand(item.command, async (uri?: vscode.Uri) => {
        try {
          return await execute(item.command.split('.')[1], uri?.scheme === 'file' ? uri : undefined)
        } catch (error) {
          const reason = fail(error)
          out.appendLine(reason.message ?? 'error')
          void vscode.window.showErrorMessage(reason.message ?? 'SSRTOS 命令失败')
          return reason
        } finally {
          refresh()
        }
      }),
    )
  }
  ctx.subscriptions.push(
    status,
    out,
    runner,
    checks,
    {
      dispose() {
        for (const editor of editors) editor.dispose()
      },
    },
    vscode.workspace.onDidOpenTextDocument((d) => checks.schedule(d, 80)),
    vscode.workspace.onDidSaveTextDocument((d) => checks.schedule(d, 80)),
    vscode.workspace.onDidChangeTextDocument((e) => checks.schedule(e.document, 400)),
    vscode.window.onDidChangeActiveTextEditor(refresh),
    vscode.workspace.onDidGrantWorkspaceTrust(refresh),
  )
  for (const d of vscode.workspace.textDocuments) checks.schedule(d, 100)
  refresh()
  if (vscode.workspace.isTrusted) {
    void projects
      .discover()
      .then((matches) => {
        if (matches.length === 1 && !projects.current) {
          projects.current = matches[0]
          refresh()
        }
      })
      .catch((e) => out.appendLine(String(e)))
  }
  // Read-only discovery and view state for integrations. No execution API.
  return {
    discover: () => projects.discover(),
    views: () => [...editors].map((e) => e.configuration),
  }
}
