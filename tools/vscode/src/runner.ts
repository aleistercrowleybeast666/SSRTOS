import * as vscode from 'vscode'
import { spawn, ChildProcessWithoutNullStreams } from 'node:child_process'
import { existsSync, realpathSync } from 'node:fs'
import * as path from 'node:path'

export type Data = Record<string, any>
export type Result = {
  ok: boolean
  data?: any
  code?: string
  diagnostic?: Data
  message?: string
  verification?: Data
}
export function requireTrust() {
  if (!vscode.workspace.isTrusted) throw new Error('当前工作区处于受限模式，SSRTOS 不会启动本地工具。')
}
function settings() {
  const config = vscode.workspace.getConfiguration('ssrtos')
  const win = process.platform === 'win32'
  const sdk = config.get<string>('sdkPath') || process.env.SSRTOS_SDK || (win ? 'D:\\SSRTOS' : '')
  if (!path.isAbsolute(sdk) || !existsSync(path.join(sdk, 'arch', 'arm', 'entry.S')))
    throw new Error('请在用户设置 ssrtos.sdkPath 中指定 SDK 根目录。')
  const root = realpathSync(sdk)
  const name = win ? 'ss.exe' : 'ss'
  const cli = ['dist', 'target/debug', 'target/release']
    .map((d) => path.join(root, d, name))
    .find((filename) => existsSync(filename))
  if (!cli) throw new Error('未找到 ss CLI。请在 SDK 根目录执行 cargo build --locked -p ss-cli。')
  const env = { ...process.env, SSRTOS_SDK: root } as NodeJS.ProcessEnv
  const tools =
    config.get<string>('toolRoot') || process.env.SS_TOOLS || (win ? 'D:\\Tools\\Environment' : '')
  if (tools && path.isAbsolute(tools)) {
    const bins = [
      'Rust/cargo/bin',
      'Lean/4.19.0/bin',
      'ArmGNU/14.3-rel1/bin',
      'OpenOCD/20250710-0.12.0/bin',
      'ZephyrSDK/zephyr-sdk-1.0.1/hosttools/qemu',
    ]
      .map((d) => path.join(tools, d))
      .filter((p) => existsSync(p))
    const key = Object.keys(env).find((k) => k.toUpperCase() === 'PATH') ?? 'PATH'
    env[key] = [...bins, env[key]].join(path.delimiter)
    if (existsSync(path.join(tools, 'Rust/rustup'))) {
      env.RUSTUP_HOME = path.join(tools, 'Rust/rustup')
      env.CARGO_HOME = path.join(tools, 'Rust/cargo')
    }
    const tmp = path.join(tools, 'SSRTOS-Cache/tmp')
    if (existsSync(tmp)) env.TMP = env.TEMP = tmp
  }
  return { cli, env, root }
}
export function fail(error: unknown): Result {
  return {
    ok: false,
    code: 'SS820',
    message: error instanceof Error ? error.message : String(error),
  }
}
export class Runner implements vscode.Disposable {
  private active = new Set<ChildProcessWithoutNullStreams>()
  private disposed = false
  constructor(readonly output: vscode.OutputChannel) {}
  run(args: string[], input?: Data, stream?: (s: string) => void): Promise<Result> {
    requireTrust()
    if (this.disposed) throw new Error('工具窗口已关闭。')
    const cfg = settings()
    const full = stream ? args : [...args, '--json']
    return new Promise((resolve, reject) => {
      const child = spawn(cfg.cli, full, {
        cwd: cfg.root,
        env: cfg.env,
        windowsHide: true,
        shell: false,
        detached: process.platform !== 'win32',
      })
      this.active.add(child)
      const out: string[] = [],
        stderr: string[] = []
      let outputSize = 0
      function accept(bucket: string[], value: string) {
        if (stream) {
          stream(value)
          return
        }
        outputSize += Buffer.byteLength(value)
        if (outputSize > 32 * 1024 * 1024) {
          child.kill()
          reject(new Error('CLI 响应超过 32 MiB。'))
          return
        }
        bucket.push(value)
      }
      child.stdout.setEncoding('utf8').on('data', (v) => accept(out, v))
      child.stderr.setEncoding('utf8').on('data', (v) => accept(stderr, v))
      child.stdin.on('error', (err) => {
        if ((err as NodeJS.ErrnoException).code !== 'EPIPE') reject(err)
      })
      child.once('error', (err) => {
        this.active.delete(child)
        reject(err)
      })
      child.once('close', (code) => {
        this.active.delete(child)
        if (stream) {
          resolve({ ok: code === 0, data: { status: code, output: '' }, message: '会话已停止。' })
          return
        }
        try {
          const reply = JSON.parse(out.join('')) as Result
          if (typeof reply.ok !== 'boolean' || (code !== 0 && reply.ok))
            throw new Error('invalid CLI status')
          resolve(reply)
        } catch {
          reject(new Error(stderr.join('') || `ss 已结束，退出码 ${code ?? 'cancel'}`))
        }
      })
      child.stdin.end(input ? JSON.stringify(input) : undefined)
    })
  }
  async data(args: string[], input?: Data) {
    const reply = await this.run(args, input)
    if (!reply.ok) throw new Error(reply.message || reply.code)
    return reply.data
  }
  cancel() {
    for (const child of this.active) {
      if (!child.pid || child.exitCode !== null || child.killed) continue
      if (process.platform === 'win32') {
        const program = path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'taskkill.exe')
        const stop = spawn(program, ['/T', '/F', '/PID', String(child.pid)], {
          windowsHide: true,
          stdio: 'ignore',
          shell: false,
        })
        stop.once('error', () => child.kill())
      } else {
        try {
          process.kill(-child.pid, 'SIGTERM')
        } catch {
          child.kill()
        }
      }
    }
  }
  dispose() {
    this.disposed = true
    this.cancel()
  }
}
export const commands = new Set([
  'catalog',
  'source',
  'source-read',
  'source-edit',
  'platform',
  'doctor',
  'editor',
  'draft',
  'save',
  'validate',
  'configure',
  'scaffold',
  'driver-preview',
  'generate',
  'build',
  'test',
  'analyze',
  'verify',
  'impact',
  'report',
  'clean',
  'port-check',
  'realtime',
  'realtime-check',
  'realtime-matrix',
  'realtime-matrix-check',
])
export function toolArguments(action: string, project: string | undefined, options: Data) {
  if (!commands.has(action)) throw new Error('未知的 SSRTOS 编辑器操作。')
  if (action === 'source-read' || action === 'source-edit') {
    if (!project) throw new Error('请先打开工程。')
    if (action === 'source-edit') return ['source', project, '--edit']
    const file = options.data?.path
    if (typeof file !== 'string' || file.startsWith('--') || !/^[a-zA-Z0-9_./-]{1,256}$/.test(file))
      throw new Error('需要工程内的源码文件。')
    return ['source', project, '--read', file]
  }
  if (action === 'driver-preview') {
    const { manifest, owner, grant } = options.data || {}
    if (
      !project ||
      typeof manifest !== 'string' ||
      !/^(?:[A-Za-z0-9_][A-Za-z0-9_.-]*\/)*driver\.toml$/.test(manifest) ||
      typeof owner !== 'string' ||
      !/^[A-Za-z][A-Za-z0-9_]{0,47}$/.test(owner)
    )
      throw new Error('需要工程内的 driver.toml 相对路径和应用名。')
    return ['driver', 'add', project, manifest, '--app', owner, ...(grant === true ? ['--grant'] : [])]
  }
  const timing = action.startsWith('realtime')
  const args = action === 'port-check' ? ['port', 'check'] : [timing ? 'realtime' : action]
  if (!['catalog', 'doctor'].includes(action)) {
    if (!project) throw new Error('请先打开工程。')
    args.push(project)
  }
  if (timing && action.includes('-matrix')) args.push('--matrix')
  if (timing && action.endsWith('-check')) args.push('--check')
  if (options.sim === true && ['analyze', 'impact', 'report', 'verify'].includes(action))
    args.push('--simulation')
  if (action === 'scaffold' && options.apply === true) args.push('--apply')
  return args
}
