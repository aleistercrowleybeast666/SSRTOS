import * as vscode from 'vscode'
import * as path from 'node:path'
import { readFileSync } from 'node:fs'
import { randomBytes } from 'node:crypto'
import { Data, Runner, requireTrust, fail, Result, toolArguments } from './runner'
import { Projects, requireSaved, same, folderDialog } from './projects'
import { Checks } from './language'

function editorHtml(root: vscode.Uri, web: vscode.Webview) {
  const from = (name: string) => web.asWebviewUri(vscode.Uri.joinPath(root, name)).toString()
  const nonce = randomBytes(18).toString('base64')
  const original = readFileSync(vscode.Uri.joinPath(root, 'index.html').fsPath, 'utf8')
  return original
    .replace(
      /content="default-src[^"]*"/,
      `content="default-src 'none'; script-src 'nonce-${nonce}'; style-src ${web.cspSource} 'unsafe-inline'; img-src ${web.cspSource} data:; connect-src 'none'; base-uri 'none'; form-action 'none'"`,
    )
    .replace('href="studio.css"', `href="${from('studio.css')}"`)
    .replace('src="studio.js"', `nonce="${nonce}" src="${from('studio.js')}"`)
}
export class Editor implements vscode.Disposable {
  private panel: vscode.WebviewPanel
  private readonly runner: Runner
  private readonly subscriptions: vscode.Disposable[] = []
  private pending: Promise<void> = Promise.resolve()
  private dirty = false
  private selectedIoc?: string
  private starterIoc?: string
  private starterParent?: string
  private fatSource?: string
  private fatParent?: string
  private vendorPack?: string
  private upgradeSdk?: string
  private disposed = false
  private page = ''
  adapter = 'stlink'
  private ready = false
  private received?: Data
  private verified = ''
  private checkStatus = ''
  private image = ''
  private review = ''
  private realtime = 0
  private writing = false
  private revision = ''
  private delayed?: NodeJS.Timeout
  constructor(
    private ctx: vscode.ExtensionContext,
    private projects: Projects,
    private checks: Checks,
    private folder: string | undefined,
    private initial: string,
    onDispose: () => void,
  ) {
    const web = vscode.Uri.joinPath(ctx.extensionUri, 'out', 'web')
    this.runner = new Runner(projects.runner.output)
    this.panel = vscode.window.createWebviewPanel('ssrtos.studio', 'SSStudio', vscode.ViewColumn.Active, {
      enableScripts: true,
      retainContextWhenHidden: true,
      localResourceRoots: [web],
      enableCommandUris: false,
    })
    this.panel.iconPath = vscode.Uri.joinPath(ctx.extensionUri, 'media', 'logo.png')
    this.updateTitle()
    this.subscriptions.push(
      this.panel.onDidDispose(() => {
        this.disposed = true
        this.runner.dispose()
        clearTimeout(this.delayed)
        for (const sub of this.subscriptions) sub.dispose()
        onDispose()
      }),
      this.panel.webview.onDidReceiveMessage((p: Data) => {
        if (!p || typeof p.op !== 'string' || !Number.isSafeInteger(p.id)) return
        if (p.op === 'cancel') {
          this.runner.cancel()
          this.post({ id: p.id, ok: true })
          return
        }
        this.pending = this.pending
          .then(() => this.reply(p))
          .catch((e) => this.runner.output.appendLine(String(e)))
      }),
    )
    const watcher = vscode.workspace.createFileSystemWatcher('**/{hardware,system}.toml')
    const changed = (uri: vscode.Uri) => {
      if (this.writing || !this.folder || !same(path.dirname(uri.fsPath), this.folder)) return
      clearTimeout(this.delayed)
      this.delayed = setTimeout(() => void this.checkDisk(), 300)
    }
    this.subscriptions.push(
      watcher,
      watcher.onDidChange(changed),
      watcher.onDidCreate(changed),
      watcher.onDidDelete(changed),
    )
    this.panel.webview.html = editorHtml(web, this.panel.webview)
  }
  private async checkDisk() {
    if (!this.folder || this.writing || this.disposed || !this.revision) return
    try {
      const now = await this.runner.data(['editor', this.folder])
      if (now.revision !== this.revision) this.post({ event: 'changed' })
    } catch {
      this.post({ event: 'changed' })
    }
  }
  private updateTitle() {
    this.panel.title =
      (this.dirty ? '● ' : '') + 'SSStudio' + (this.folder ? ' · ' + path.basename(this.folder) : '')
  }
  private post(value: Data) {
    if (!this.disposed) void this.panel.webview.postMessage(value)
  }
  show(page: string) {
    this.panel.reveal()
    this.initial = page
    if (this.ready) this.post({ event: 'navigate', data: { page } })
  }
  reflect(action: string, revision: string, result?: Data, failure?: Result) {
    const data = { action, revision, result, failure }
    if (this.ready) this.post({ event: 'result', data })
    else this.received = data
  }
  matches(folder?: string) {
    return this.folder && folder ? same(this.folder, folder) : !this.folder && !folder
  }
  get configuration() {
    return {
      page: this.page,
      adapter: this.adapter,
      folder: this.folder,
      ready: this.ready,
      dirty: this.dirty,
      image: this.image,
      verified: this.verified,
      checkStatus: this.checkStatus,
      review: this.review,
      realtime: this.realtime,
    }
  }
  private async reply(packet: Data) {
    if (this.disposed) return
    let reply: Result
    try {
      requireTrust()
      reply = await this.handle(packet)
    } catch (e) {
      reply = fail(e)
    }
    if (packet.id > 0) this.post({ ...reply, id: packet.id })
  }
  private async workbench(action: string, data: Data, choose: boolean, apply: boolean): Promise<Result> {
    const args = ['studio', action]
    const skip: Result = { ok: true, data: null }
    const writes = [
      'vendor',
      'vendor-clear',
      'install',
      'create',
      'create-card',
      'sdk-upgrade',
      'sdk-rollback',
    ]
    if (apply && !writes.includes(action)) throw new Error('当前操作不支持应用修改。')
    if (
      ['sdk-status', 'assess-project', 'vendor', 'vendor-clear', 'sdk-upgrade', 'sdk-rollback'].includes(
        action,
      )
    ) {
      if (!this.folder || this.dirty) throw new Error('请先打开并保存工程。')
      requireSaved(this.folder)
      args.push('--project', this.folder)
    }
    switch (action) {
      case 'assess-ioc':
        if (choose) {
          const file = await vscode.window.showOpenDialog({
            filters: { STM32CubeMX: ['ioc'] },
            canSelectMany: false,
          })
          if (!file || file[0].scheme !== 'file') return skip
          this.starterIoc = file[0].fsPath
          this.starterParent = undefined
        }
        if (!this.starterIoc) throw new Error('请先选择 IOC。')
        args.push('--ioc', this.starterIoc)
        break
      case 'create':
        if (!this.starterIoc) throw new Error('请先选择 IOC。')
        if (!apply) this.starterParent = await folderDialog('选择新工程的上级目录')
        if (!this.starterParent) return skip
        args.push('--parent', this.starterParent, '--ioc', this.starterIoc)
        break
      case 'create-card':
        if (!apply) {
          this.fatParent = undefined
          this.fatSource = await folderDialog('选择 FatFs R0.12c 的 src 目录')
          if (this.fatSource) this.fatParent = await folderDialog('选择新工程的上级目录')
        }
        if (!this.fatSource || !this.fatParent) return skip
        args.push('--parent', this.fatParent, '--asset', this.fatSource)
        break
      case 'vendor':
        if (!apply) this.vendorPack = await folderDialog('选择包含 Drivers 的 STM32Cube 固件包或工程目录')
        if (!this.vendorPack) return skip
        args.push('--asset', this.vendorPack)
        break
      case 'sdk-upgrade':
        if (!apply) this.upgradeSdk = await folderDialog('选择目标 SDK 根目录')
        if (!this.upgradeSdk) return skip
        args.push('--asset', this.upgradeSdk)
        break
      case 'sdk-register':
      case 'chip-generate':
      case 'chip-select': {
        const folder = await folderDialog(
          action === 'sdk-register' ? '选择要注册的 SDK 根目录' : '选择芯片描述的版本库目录',
        )
        if (!folder) return skip
        args.push('--asset', folder)
        break
      }
      case 'tools':
      case 'install':
      case 'sdk-list':
      case 'sdk-status':
      case 'sdk-rollback':
      case 'assess-chip':
      case 'assess-project':
      case 'vendor-clear':
      case 'solve':
      case 'check':
      case 'chip-list':
      case 'chip-inspect':
        break
      default:
        throw new Error('未知的 SSRTOS 工作台操作。')
    }
    if (apply) args.push('--apply')
    this.writing = apply
    try {
      const result = await this.runner.run(args, data)
      if (apply && result.ok) {
        if (action === 'create' || action === 'create-card') {
          this.projects.current = this.folder = result.data.project
          this.starterIoc =
            this.starterParent =
            this.selectedIoc =
            this.fatSource =
            this.fatParent =
              undefined
          this.updateTitle()
        }
        this.vendorPack = this.upgradeSdk = undefined
      }
      return result
    } finally {
      this.writing = false
    }
  }
  private async handle(p: Data): Promise<Result> {
    const action = String(p.action ?? ''),
      data = p.data ?? {}
    const ok = (data: any = null) => ({ ok: true, data })
    const dir = this.folder
    switch (p.op) {
      case 'init':
        return ok({
          project: dir,
          host: 'VS Code',
          page: this.initial,
          appearance: this.ctx.globalState.get('ssstudio.appearance.v1'),
        })
      case 'appearance':
        if (
          ['zh-CN', 'en'].includes(data.language) &&
          ['light', 'dark'].includes(data.theme) &&
          typeof data.compact === 'boolean'
        ) {
          await this.ctx.globalState.update('ssstudio.appearance.v1', {
            language: data.language,
            theme: data.theme,
            compact: data.compact,
          })
        }
        return ok()
      case 'dirty':
        this.dirty = !!data.dirty
        this.updateTitle()
        return ok()
      case 'view':
        this.page = String(data.page)
        this.adapter = data.adapter === 'cmsis-dap' ? 'cmsis-dap' : 'stlink'
        this.ready = data.ready === true
        this.image = String(data.image ?? '')
        this.verified = String(data.verified ?? '')
        this.checkStatus = String(data.checkStatus ?? '')
        this.review = String(data.review ?? '')
        this.realtime = Number(data.realtime ?? 0)
        if (this.ready && this.received) {
          this.post({ event: 'result', data: this.received })
          this.received = undefined
        }
        return ok()
      case 'failed':
        this.runner.output.appendLine(String(data.message))
        return ok()
      case 'studio':
        return this.workbench(action, data, p.choose === true, p.apply === true)
      case 'new':
      case 'pick': {
        const chosen =
          p.op === 'new'
            ? await this.projects.create(
                String(data.name),
                String(data.template),
                String(data.mcu ?? ''),
                data.shared === true,
              )
            : await this.projects.choose(undefined, true)
        if (!chosen) return ok()
        const result = await this.runner.run(['editor', chosen])
        if (!result.ok) return result
        this.selectedIoc = undefined
        this.folder = chosen
        this.updateTitle()
        return ok({ project: chosen })
      }
      case 'ioc': {
        if (!dir) throw new Error('请先打开工程。')
        requireSaved(dir)
        const file = await vscode.window.showOpenDialog({
          filters: { STM32CubeMX: ['ioc'] },
          canSelectMany: false,
        })
        if (!file || file[0].scheme !== 'file') return ok()
        this.selectedIoc = file[0].fsPath
        return this.runner.run(['import-ioc', this.selectedIoc, dir])
      }
      case 'ioc-review':
      case 'ioc-apply': {
        if (!dir || !this.selectedIoc || this.dirty) throw new Error('请先保存工程并选择 IOC。')
        requireSaved(dir)
        const args = ['import-ioc', this.selectedIoc, dir]
        if (['ioc', 'local'].includes(data.prefer)) args.push('--prefer', data.prefer)
        if (data.keep === true) args.push('--keep-clock')
        if (p.op === 'ioc-apply') {
          if (typeof data.review !== 'string' || !/^[0-9a-f]{64}$/.test(data.review))
            throw new Error('请先核对差异。')
          args.push('--apply', '--review', data.review)
          this.writing = true
        }
        try {
          const result = await this.runner.run(args)
          if (result.ok && p.op === 'ioc-apply') {
            this.selectedIoc = undefined
            this.revision = result.data.saved.revision
            this.checks.publish(dir)
          }
          return result
        } finally {
          this.writing = false
        }
      }
      case 'cli': {
        const args = toolArguments(action, dir, p)
        if (dir && !['editor', 'catalog', 'doctor', 'draft'].includes(action)) requireSaved(dir)
        if (action === 'save' || action === 'source-edit') this.writing = true
        try {
          const result = await this.runner.run(
            args,
            ['save', 'draft', 'source-edit'].includes(action) ? data : undefined,
          )
          if (dir && result.ok && ['save', 'editor', 'source-edit'].includes(action)) {
            this.revision = result.data.revision
            this.checks.publish(dir, result.data.diagnostic)
          }
          if (dir && result.diagnostic && action !== 'draft') this.checks.publish(dir, result.diagnostic)
          if (!['draft', 'catalog', 'editor'].includes(action))
            this.runner.output.appendLine(`ss ${action}  ${result.ok ? 'OK' : result.message}`)
          return result
        } finally {
          this.writing = false
        }
      }
      case 'bench': {
        if (
          !dir ||
          !['flash', 'debug', 'monitor', 'identify', 'observe', 'cycles', 'inspect'].includes(action)
        )
          throw new Error('未知的台架操作。')
        requireSaved(dir)
        const args = [action, dir]
        if (action === 'observe' && data.halt === true) args.push('--halt-check')
        const keys =
          action === 'monitor'
            ? ['port', 'baud', 'seconds', 'send']
            : action === 'observe'
              ? ['adapter', 'probe', 'seconds']
              : ['adapter', 'probe']
        for (const key of keys) {
          if (data[key] !== undefined && data[key] !== '') args.push('--' + key, String(data[key]))
        }
        if (!p.execute) return this.runner.run(args)
        const plan = await this.runner.data(args)
        if (plan.board !== data.confirm) throw new Error('目标确认不符。')
        const answer = await vscode.window.showWarningMessage(
          `执行 ${action} · ${plan.board}？`,
          {
            modal: true,
            detail:
              '请确认目标、探针或串口及操作内容。实际烧录会写 Flash 和复位，调试会暂停目标。采样和停核观测会暂时中断执行。\n' +
              args.slice(2).join(' '),
          },
          '执行实机操作',
        )
        if (!answer) return ok({ output: '已取消' })
        args.push('--execute', '--confirm', data.confirm)
        if (action === 'inspect') return this.runner.run(args)
        this.runner.output.show(true)
        return this.runner.run(args, undefined, (text) => {
          this.runner.output.append(text)
          this.post({ event: 'output', data: { text } })
        })
      }
      default:
        throw new Error('未定义的编辑器消息。')
    }
  }
  cancel() {
    this.runner.cancel()
  }
  dispose() {
    if (!this.disposed) this.panel.dispose()
  }
}
