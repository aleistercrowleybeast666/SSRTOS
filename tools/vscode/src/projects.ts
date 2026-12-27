import * as vscode from 'vscode'
import { existsSync, realpathSync } from 'node:fs'
import * as path from 'node:path'
import { Data, requireTrust, Runner } from './runner'

export const files = ['hardware.toml', 'system.toml']
export function projectAt(folder: string) {
  return files.every((name) => existsSync(path.join(folder, name)))
}
export function same(a: string, b: string) {
  return process.platform === 'win32'
    ? path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase()
    : path.resolve(a) === path.resolve(b)
}
export function fromFile(uri?: vscode.Uri) {
  if (!uri || uri.scheme !== 'file') return
  let p = uri.fsPath
  for (let level = 0; level < 24; level++) {
    if (projectAt(p)) return realpathSync(p)
    if (path.dirname(p) === p) break
    p = path.dirname(p)
  }
}
function insideProject(folder: string, file: string) {
  const rel = path.relative(folder, file)
  return !path.isAbsolute(rel) && rel !== '..' && !rel.startsWith('..' + path.sep)
}
export function dirtyEditors(folder: string) {
  return vscode.workspace.textDocuments.filter(
    (d) =>
      d.uri.scheme === 'file' &&
      d.isDirty &&
      ((same(path.dirname(d.fileName), folder) && files.includes(path.basename(d.fileName))) ||
        (/\.(c|h|rs|ioc)$/i.test(d.fileName) && insideProject(folder, d.fileName))),
  )
}
export function requireSaved(folder: string) {
  if (dirtyEditors(folder).length) throw new Error('VS Code 中有尚未保存的配置或源码。请先保存或撤销。')
}
export async function folderDialog(title: string) {
  const selection = await vscode.window.showOpenDialog({
    title,
    canSelectFiles: false,
    canSelectFolders: true,
    canSelectMany: false,
  })
  if (selection?.[0].scheme !== 'file') return
  return realpathSync(selection[0].fsPath)
}
export class Projects {
  current?: string
  constructor(readonly runner: Runner) {}
  async discover() {
    const folders = vscode.workspace.workspaceFolders ?? []
    const result = new Set<string>()
    for (const folder of folders) {
      if (folder.uri.scheme !== 'file') continue
      if (projectAt(folder.uri.fsPath)) {
        result.add(realpathSync(folder.uri.fsPath))
        continue
      }
      const matches = await vscode.workspace.findFiles(
        new vscode.RelativePattern(folder, '**/system.toml'),
        '**/{.ss,.git,node_modules,target,dist,.lake,ssrtos}/**',
        200,
      )
      for (const uri of matches) {
        const dir = path.dirname(uri.fsPath)
        if (projectAt(dir)) result.add(realpathSync(dir))
      }
    }
    return [...result].sort()
  }
  async choose(uri?: vscode.Uri, force = false): Promise<string | undefined> {
    requireTrust()
    if (!force) {
      const context = fromFile(uri ?? vscode.window.activeTextEditor?.document.uri)
      if (context) return (this.current = context)
      if (this.current && projectAt(this.current)) return this.current
    }
    const matches = await this.discover()
    if (!force && matches.length === 1) return (this.current = matches[0])
    const items = matches.map((dir) => ({ label: path.basename(dir), description: dir, dir }))
    const browse = {
      label: '$(folder-opened) 打开其他工程…',
      description: '选择包含两份 TOML 的目录',
      dir: '',
    }
    const picked = matches.length
      ? await vscode.window.showQuickPick([...items, browse], { placeHolder: '选择 SSRTOS 工程' })
      : browse
    if (!picked) return
    const directory = picked.dir || (await folderDialog('打开 SSRTOS 工程'))
    if (!directory) return
    if (!projectAt(directory)) throw new Error('该目录需同时包含 hardware.toml 和 system.toml。')
    return (this.current = directory)
  }
  async create(name?: string, template?: string, mcu = '', shared = false, appFolders = false) {
    requireTrust()
    if (!template) {
      const catalog = await this.runner.data(['catalog'])
      const choices = (catalog.templates as Data[]).map((t) => ({
        label: String(t.id),
        folders: t.app_folders === true,
        description: `${t.mcu} · ${t.mode} · ${t.apps} 应用`,
      }))
      const picked = await vscode.window.showQuickPick(choices, { placeHolder: '选择 SSRTOS 模板' })
      if (!picked) return
      template = picked.label
      appFolders = picked.folders
    }
    const pattern = /^[a-zA-Z][a-zA-Z0-9_]{0,47}$/
    if (!name)
      name = await vscode.window.showInputBox({
        title: '新建 SSRTOS 工程',
        value: 'my_control',
        validateInput: (v) => (pattern.test(v) ? null : '请输入字母开头、最长 48 字符的工程名。'),
      })
    if (!name) return
    if (!pattern.test(name) || !pattern.test(template)) throw new Error('无效的工程名或模板。')
    if (mcu && !pattern.test(mcu)) throw new Error('无效的目标芯片。')
    const parent = await folderDialog('选择 ' + name + ' 的上级目录')
    if (!parent) return
    const dir = path.join(parent, name)
    await this.runner.data([
      'new',
      dir,
      template,
      shared ? '--shared-sdk' : '--embed-sdk',
      ...(appFolders ? ['--app-folders'] : []),
      ...(mcu ? ['--mcu', mcu] : []),
    ])
    return (this.current = dir)
  }
}
