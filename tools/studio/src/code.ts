import { cli, Json, signal, Snapshot } from './api'
import { tr } from './locale'
import { $, dirty, info, log, model, names, state as s } from './state'
import { action, bind, btn, esc, field, note, row, tools } from './widgets'

type FileEntry = { path: string; apps: string[]; present: boolean }
type Source = { revision: string; digest: string; path: string; text: string }
function blank() {
  return {
    files: [] as FileEntry[],
    selected: null as Source | null,
    text: '',
    pending: '' as '' | 'create' | 'rename',
    filePath: '',
    owner: '',
    line: 0,
    column: 0,
  }
}
let editor = blank()
export function resetCode() {
  s.sourceDirty = false
  editor = blank()
}
export function currentFile() {
  return editor.selected?.path
}

function pick(file: Source | null) {
  editor.selected = file
  editor.pending = ''
  editor.text = file?.text ?? ''
  editor.line = 0
  editor.column = 0
  s.sourceDirty = false
}
async function refresh(want: string, line = 0, column = 0, explicit = false) {
  const list = await cli('source')
  if (list.revision !== s.revision) throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
  const files = list.files as FileEntry[]
  const first = files.find((f) => f.present && f.apps.length) ?? files.find((f) => f.present)
  const requested = files.find((f) => f.path === want)
  if (explicit && !requested && !line)
    throw new Error(tr('请检查引用的文件是否属于可编辑的工程源码。') + ' ' + want)
  const path = requested?.present ? want : explicit ? undefined : first?.path
  if (line && path !== want) throw new Error(tr('编译器指向的源码已改变。'))
  const file = path ? await cli<Source>('source-read', { data: { path } }) : null
  if (file && file.revision !== list.revision) throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
  editor.files = files
  pick(file)
  editor.line = line
  editor.column = column
  if (explicit && requested && !requested.present) {
    // A declared file can be missing when an app has just been added in TOML.
    // Offer creation, never fall through to an unrelated existing source.
    editor.pending = 'create'
    editor.filePath = want
    editor.owner = ''
  }
  if (!s.dirty || s.page === 'code') {
    s.dirty = false
    signal('dirty', { dirty: false })
  }
}

function invalidate() {
  s.last =
    s.checkError =
    s.observation =
    s.report =
    s.verified =
    s.impact =
    s.portCheck =
    s.realtime =
      null
  s.version++
}

export async function sourceAction(name: string, data: Json, assign: (snapshot: Snapshot) => void) {
  if (s.dirty && !s.sourceDirty) throw new Error(tr('请先保存配置，再编辑源码。'))
  if (name === 'source-list' || name === 'source-read') {
    if (
      s.sourceDirty &&
      !(await s.confirm(tr('放弃未保存的修改？'), tr('当前源码将恢复到磁盘版本。'), tr('放弃并继续')))
    )
      return
    await refresh(data.path ?? currentFile() ?? '', data.line, data.column, name === 'source-read' && !!data.path)
    return
  }
  if (s.sourceDirty && name !== 'source-save') throw new Error(tr('请先保存当前源码。'))
  const file = editor.selected
  if (!file && name !== 'source-create') throw new Error(tr('请先选择文件。'))
  const revision = s.revision
  const path = name === 'source-create' ? editor.filePath.trim() : file!.path
  const edit =
    name === 'source-create'
      ? { action: 'create', text: '', app: path.endsWith('.h') ? null : editor.owner || null }
      : name === 'source-rename'
        ? { action: 'rename', digest: file!.digest, to: editor.filePath.trim() }
        : { action: 'save', digest: file!.digest, text: editor.text }
  const saved = await cli('source-edit', { data: { revision, path, edit } })
  invalidate()
  if (saved.config_changed) {
    const snapshot = await cli<Snapshot>('editor')
    if (snapshot.revision !== saved.revision) throw new Error(tr('磁盘配置已变化。请重新载入后再操作。'))
    assign(snapshot)
  }
  pick(saved)
  s.dirty = false
  signal('dirty', { dirty: false })
  if (saved.config_backup || saved.source_backup)
    log(tr('保存前备份') + '  ' + [saved.config_backup, saved.source_backup].filter(Boolean).join(' · '))
  log('ss source  ' + saved.path + '  ✓')
  if (name !== 'source-save') await refresh(saved.path)
  info(tr('已保存') + '  ' + saved.path)
}

function prepare(action: 'create' | 'rename', path = '') {
  editor.pending = action
  editor.filePath = action === 'rename' ? (currentFile() ?? '') : path
  editor.owner = path ? '' : (model().system.apps[s.selectedApp]?.name ?? '')
  s.render()
  $<HTMLInputElement>('[data-key=filePath]')?.select()
}

function fileForm() {
  const create = editor.pending === 'create'
  return `<section class="file-form">${field(tr('工程内路径'), editor, 'filePath', { local: true, placeholder: 'apps/sensor.c' })}
    ${create ? field(tr('加入应用'), editor, 'owner', { local: true, choices: ['', ...names()], placeholder: tr('仅创建文件') }) : ''}
    ${tools(
      btn(create ? tr('创建') : tr('确认改名'), () => s.command('source-' + editor.pending), {
        kind: 'primary',
        id: 'source-confirm',
      }),
      btn(tr('取消'), () => {
        editor.pending = ''
        s.render()
      }),
    )}
    <small>${create ? tr('头文件只保存到磁盘。') : tr('同时更新应用源码清单。请自行检查引用和模块名。')}</small></section>`
}

export function code(numbers: () => void) {
  if (s.dirty && !s.sourceDirty) return note(tr('请先保存配置，再编辑源码。'))
  const file = editor.selected
  const sidebar = editor.files
    .map(
      (f) =>
        `<button type="button" class="file-row ${currentFile() === f.path ? 'active' : ''}" data-file="${esc(f.path)}"
    ${action(() => (f.present ? s.command('source-read', { path: f.path }) : prepare('create', f.path)))} ${s.sourceDirty || editor.pending ? 'disabled' : ''}>
    <span>${esc(f.path)}</span><small>${f.present ? esc(f.apps.join(', ') || tr('未独立编译')) : tr('缺失 · 创建')}</small></button>`,
    )
    .join('')
  return `<div class="code-pane"><aside class="file-tree">${row(
    btn(tr('新建文件'), () => prepare('create'), {
      id: 'source-new',
      icon: 'new',
      kind: 'soft small',
      disabled: s.sourceDirty || !!editor.pending,
    }),
    btn('', () => s.command('source-list'), {
      id: 'source-refresh',
      kind: 'quiet square',
      icon: 'reset',
      title: tr('重新载入'),
    }),
  )}
    <div class="file-list">${sidebar}</div></aside>
    <div class="code-main">${editor.pending ? fileForm() : ''}
    ${
      file
        ? `${row(
            `<strong class="file-title" title="${esc(file.path)}">${esc(file.path)}</strong>`,
            tools(
              btn(tr('重命名'), () => prepare('rename'), {
                id: 'source-rename',
                kind: 'quiet small',
                disabled: s.sourceDirty || !!editor.pending,
              }),
              btn(tr('保存文件'), () => s.command('save'), {
                kind: 'soft small',
                icon: 'save',
                id: 'source-save',
                disabled: !s.sourceDirty,
              }),
            ),
          )}
    <div class="source-editor"><pre id="numbers"></pre><textarea id="source" aria-label="${esc(file.path)}" wrap="off" spellcheck="false"
      autocorrect="off" autocapitalize="off" ${editor.pending ? 'readonly' : ''} ${bind((el) => {
        editor.text = file.text.includes('\r\n') ? el.value.replace(/\n/g, '\r\n') : el.value
        s.sourceDirty = true
        dirty()
        numbers()
      })}></textarea></div>`
        : note(tr('选择或创建一个源码文件。'))
    }
    </div></div>`
}

export function mountCode() {
  const area = $<HTMLTextAreaElement>('#source')
  if (!area) return
  area.value = editor.text
  if (editor.line) {
    const rows = area.value.split('\n')
    const row = Math.min(rows.length - 1, Math.max(0, editor.line - 1))
    const prefix = rows.slice(0, row).reduce((n, t) => n + t.length + 1, 0)
    const pos = prefix + Math.min(rows[row].length, Math.max(0, editor.column - 1))
    area.focus()
    area.setSelectionRange(pos, Math.max(pos, prefix + rows[row].length))
    area.scrollTop = Math.max(0, row * 21 - area.clientHeight / 3)
    editor.line = 0
  }
}
