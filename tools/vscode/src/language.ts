import * as vscode from 'vscode'
import * as path from 'node:path'
import { readFileSync } from 'node:fs'
import { Data, Runner } from './runner'
import { files, projectAt, same } from './projects'

const notes: Record<string, string> = {
  version: '配置格式版本为整数 1。驱动包的 version 是由三段数字组成的版本字符串。',
  format: '驱动清单格式，当前为 1。',
  drivers: '本应用的驱动注册。构建只读取工程配置中已展开的配方。',
  targets: '兼容的完整 MCU 型号。',
  conditions: '驱动使用者需要核对的条件，不作为自动验证结果。',
  interface: '标准 ss_driver_ 接口去掉前缀后的名称。',
  requires: '需要的设备实例、操作、端点闭区间、独占要求和外设设置。',
  dependencies: '同一应用内的其他包名以及精确版本。',
  mode: 'Standard 可按需选择功能。Protected 强制静态分区、MPU、预算、时间窗口及构建检查。模式不代表认证等级。',
  cpu_hz: 'CPU 频率，Hz。必须和目标启动时钟匹配。',
  ram_bytes: '可用连续 RAM 或应用 RAM 配额，单位为字节。',
  flash_bytes: 'Flash 区域容量，单位为字节。',
  tick_hz: '每秒系统 tick 数，必须可整除 CPU 频率。',
  quantum_ticks: '同级轮转长度，0 关闭。',
  frame_ticks: '循环主帧周期。与 windows 一起配置。',
  priority: '调度优先级 0..31，0 最高。',
  latency: '可选的周期节拍停止延迟模型，全部费用均需由项目提供依据。',
  min_cpu_hz: '运行时最低可信 CPU 频率，用于保守地换算为 ns。',
  stop_limit_ns: '允许的停止延迟，单位 ns，包含采样误差与响应。',
  max_intervals_per_budget: '一个预算补充周期内最多有几段连续执行。',
  delivery_cycles: '定时器事件传递的最大周期数。',
  masked_cycles: '中断被屏蔽导致的最大延迟。',
  higher_irq_cycles: '高优先级中断在响应期间的累计占用上界。',
  exception_cycles: '异常入口和返回开销上界。',
  tick_body_cycles: '节拍处理路径上界。',
  dispatch_cycles: '调度和切换路径上界。',
  fpu_cycles: '浮点上下文额外开销，上界不能遗漏惰性保存。',
  mpu_cycles: 'MPU 重配置和屏障开销上界。',
  memory_cycles: '存储器等待和缓存未命中额外开销。',
  contention_cycles: '总线和共享资源争用的附加开销。',
  threshold: '抢占阈值不能大于本线程的优先级数值。',
  stack_bytes: '静态线程栈按 8 字节对齐。动态配额中为所有动态线程的总栈。',
  ipc: '本应用静态通信对象。构建器按类型和容量裁剪。',
  links:
    '应用内部的单向事件链。每条连接指定 target、mask、bits 和可选 all。总数最多 512，构建器会拒绝环。',
  mask: '事件来源的非零位掩码，只有本次发布命中其中一位才检查触发条件。',
  bits: '条件满足时在目标事件组置位的非零掩码。',
  all: '事件链的全部位匹配。启用后允许合并同一来源以前保留的位，默认命中任一位。',
  members: 'WaitSet 按声明顺序返回可读位图，最多 32 个同应用的信号量、队列、事件、字节流、消息或块池。',
  block_bytes: '仅用于 Pool。每块 4 至 1024 B，按 4 B 对齐。系统最多 256 个块，传递后原句柄失效。',
  capacity: '队列和块池使用元素个数。Stream 和 Message 使用字节数，每条消息另占 2 B。',
  overflow: '静态队列支持 reject、drop_oldest、block 和 fault。其他应用内对象只接受 reject。',
  notify: '为该线程保留直接通知槽。',
  budget_trace:
    '可选，默认 false。Protected 实板的 TIM5 预算观测仅支持主 SRAM 和关闭数据缓存，额外占用 16,480 B。仿真返回 SS512。',
  budget_ticks: '预算和 replenish_ticks 应配套。Standard 中 0/0 表示不限制。',
  period_ticks: '工作发布周期，配合 ss_kernel_job_complete 使用。',
  deadline_ticks: '相对截止期，单位 tick。',
  wcet_ticks: '声明的最坏执行时间假设。没有实测或证明时应保留空缺。',
  irq_bound_ticks: '每帧 IRQ 总开销假设。',
  overhead_ticks: '每帧内核与恢复成本假设。',
  from: '输出端点 app.port 或 @topic。',
  to: '输入端点 app.port，要求单写者。',
  channel: '与两端 accepts 和数据类型兼容的通道。Stream 使用 u8，按字节传输。',
  data_type:
    'u32、u8、bytes4 或区分大小写的自定义类型名。定长消息仅用于 Cortex-M 的 State、Queue 与 Buffer。',
  message_bytes: '定长消息为 1..512 B，单次发布所有直连与主题订阅合计最多 1024 B。标量端口省略或填 0。',
  schema_version: '定长消息版本 1..65535，须与对端类型名和长度一起匹配。标量端口省略或填 0。',
  max_age_ticks: '数据有效期，0 表示不检查过期。',
  shared: '仅支持 State 的受控共享。',
  entry: '唯一的 C ABI 入口符号，Rust 需导出未改名的 extern "C" 函数。',
  opt: '0 / 1 / 2 / 3 / s / z。Protected 强制 0。',
  lean: '构建时运行 Lean 4 抽象模型与配置检查。',
  impact: '构建证据和变更影响。Protected 强制启用。',
  lto: '链接时优化。与独立应用分区、部分重启配置不兼容。',
  init: '设备设置中用 1 启用内置驱动。驱动包中用字符串指定所属应用调用的无参数 SsResult 初始化函数。',
  stepped:
    '启用的 F103/F407 SPI1、I2C1/2 或 F103/F407/G474/H743 ADC1/3 可填 1 使用分步操作。需周期节拍和权限检查。Protected 强制启用。',
  bus_clear: 'I2C 总线恢复会产生 GPIO 脉冲，分步传输不允许启用。',
  rx_irq:
    '启用一个串口的接收中断。按目标路由设置 TX、RX、IRQ，须有独占读授权。USART2 可同时配置 TX DMA。',
  irq: '按平台表提供 IRQ。串口接收中断要求 USART1 使用 37、USART2 使用 38。',
}

function deref(schema: Data, field: Data): Data {
  if (!field) return {}
  if (field.$ref) return schema.definitions?.[field.$ref.split('/').pop()] ?? {}
  if (field.allOf) return { ...field, ...deref(schema, field.allOf[0]) }
  if (field.anyOf)
    return deref(
      schema,
      field.anyOf.find((n: Data) => n.type !== 'null'),
    )
  return field
}
function section(doc: vscode.TextDocument, position: vscode.Position, schema: Data) {
  const section = /^\s*\[{1,2}([A-Za-z_0-9.]+)\]{1,2}/
  let current = schema
  for (let i = position.line; i >= 0; i--) {
    const parts = doc.lineAt(i).text.match(section)?.[1].split('.')
    if (!parts) continue
    for (const part of parts) {
      current = deref(schema, current.properties?.[part])
      if (current.items) current = deref(schema, current.items)
    }
    break
  }
  return current.properties ?? {}
}
function detail(name: string, property: Data) {
  const desc = (property.enum ?? [property.format ?? property.type ?? 'table']).join(' | ')
  return [notes[name], desc, property.default != null ? '默认值 ' + JSON.stringify(property.default) : '']
    .filter(Boolean)
    .join('\n\n')
}
export function registerLanguage(ctx: vscode.ExtensionContext) {
  const load = (name: string) =>
    JSON.parse(readFileSync(path.join(ctx.extensionPath, 'out', name), 'utf-8'))
  const schemas: Record<string, Data> = {
    'hardware.toml': load('hardware.schema.json'),
    'system.toml': load('system.schema.json'),
    'driver.toml': load('driver.schema.json'),
  }
  const docs: Record<string, { signature: string; summary: string; file: string; devices?: string[] }> =
    load('api.json')
  const methods = 'ss::driver::Device::'
  const selectors = Object.keys(schemas).map((file) => ({ scheme: 'file', pattern: '**/' + file }))
  const languages = ['c', 'cpp', 'rust'].map((language) => ({ scheme: 'file', language }))
  ctx.subscriptions.push(
    vscode.languages.registerCompletionItemProvider(
      selectors,
      {
        provideCompletionItems(document, pos) {
          const schema = schemas[path.basename(document.fileName)]
          if (!schema) return []
          const fields = section(document, pos, schema)
          const prefix = document.lineAt(pos.line).text.substring(0, pos.character)
          const key = prefix.match(/^\s*(\w+)\s*=\s*(?:\[[^\]]*)?["']?\w*$/)?.[1]
          if (key) {
            let prop = deref(schema, fields[key])
            if (prop.items) prop = deref(schema, prop.items)
            const choices =
              prop.enum ??
              (prop.type === 'boolean'
                ? ['true', 'false']
                : key === 'opt'
                  ? ['0', '1', '2', '3', 's', 'z']
                  : [])
            return choices.map((v: string) => {
              const item = new vscode.CompletionItem(v, vscode.CompletionItemKind.EnumMember)
              item.insertText = /["']\w*$/.test(prefix) || prop.type === 'boolean' ? v : JSON.stringify(v)
              return item
            })
          }
          return Object.keys(fields).map((name) => {
            const prop = deref(schema, fields[name])
            const item = new vscode.CompletionItem(name, vscode.CompletionItemKind.Property)
            item.documentation = detail(name, prop)
            const value =
              prop.default ??
              prop.enum?.[0] ??
              ({ boolean: false, integer: 0, array: [], string: '' } as Data)[prop.type]
            item.insertText = new vscode.SnippetString()
              .appendText(name + ' = ')
              .appendPlaceholder(value === undefined ? '{}' : JSON.stringify(value))
            return item
          })
        },
      },
      '=',
      '"',
      ' ',
    ),
    vscode.languages.registerHoverProvider(selectors, {
      provideHover(document, pos) {
        const range = document.getWordRangeAtPosition(pos, /[\w]+/)
        if (!range) return
        const key = document.getText(range)
        const schema = schemas[path.basename(document.fileName)]
        if (!schema) return
        const field = section(document, pos, schema)[key]
        if (field || notes[key])
          return new vscode.Hover(
            new vscode.MarkdownString()
              .appendCodeblock(key, 'toml')
              .appendText(detail(key, deref(schema, field))),
          )
      },
    }),
    vscode.languages.registerHoverProvider(languages, {
      provideHover(doc, pos) {
        const range = doc.getWordRangeAtPosition(
          pos,
          /\b(?:ss::(?:[A-Za-z_0-9]+::)*[A-Za-z_0-9]+|ss_[a-z0-9_]+|HANDLE_[A-Z0-9_]+\.[a-z0-9_]+)\b/,
        )
        if (!range) return
        const text = doc.getText(range)
        const receiver = text.match(/^HANDLE_([A-Z0-9_]+)\.([a-z0-9_]+)$/)
        if (receiver && doc.languageId !== 'rust') return
        const item = docs[receiver ? methods + receiver[2] : text]
        if (!item || (receiver && !item.devices?.includes(receiver[1]))) return
        return new vscode.Hover(
          new vscode.MarkdownString()
            .appendCodeblock(item.signature, doc.languageId)
            .appendText(item.summary + '\n\n' + item.file),
          range,
        )
      },
    }),
    vscode.languages.registerCompletionItemProvider(
      languages,
      {
        provideCompletionItems(doc, pos) {
          const before = doc.lineAt(pos.line).text.slice(0, pos.character)
          const receiver =
            doc.languageId === 'rust' && before.match(/\bHANDLE_([A-Z0-9_]+)\.([a-z0-9_]*)$/)
          const prefix = receiver
            ? receiver[2]
            : before.match(/\b(?:ss_[a-z0-9_]*|ss::[A-Za-z0-9_:]*)$/)?.[0]
          if (prefix === undefined) return []
          return Object.keys(docs)
            .filter((name) =>
              receiver
                ? name.startsWith(methods + prefix) && docs[name].devices?.includes(receiver[1])
                : name.startsWith(prefix),
            )
            .map((name) => {
              const item = new vscode.CompletionItem(
                receiver ? name.slice(methods.length) : name,
                receiver ? vscode.CompletionItemKind.Method : vscode.CompletionItemKind.Function,
              )
              item.range = new vscode.Range(pos.translate(0, -prefix.length), pos)
              item.detail = docs[name].signature
              item.documentation = docs[name].summary
              return item
            })
        },
      },
      '_',
      ':',
      '.',
    ),
  )
}
export class Checks implements vscode.Disposable {
  readonly collection = vscode.languages.createDiagnosticCollection('ssrtos')
  private readonly pending = new Map<string, NodeJS.Timeout>()
  private readonly sequence = new Map<string, number>()
  constructor(private runner: Runner) {}
  private readonly sourceFiles = new Map<string, string>()
  publish(folder: string, d?: Data) {
    const prior = this.sourceFiles.get(folder)
    if (prior) this.collection.delete(vscode.Uri.file(path.join(folder, prior)))
    this.sourceFiles.delete(folder)
    const names = [...files]
    if (
      d?.field === 'source' &&
      typeof d.file === 'string' &&
      /^(?:[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\/)*[a-zA-Z0-9_-][a-zA-Z0-9_.-]*\.(c|h|rs)$/.test(d.file)
    ) {
      this.sourceFiles.set(folder, d.file)
      names.push(d.file)
    }
    for (const name of names) {
      const uri = vscode.Uri.file(path.join(folder, name))
      this.collection.delete(uri)
      if (!d || d.file !== name) continue
      const row = Math.max(0, (d.line || 1) - 1)
      const current = vscode.workspace.textDocuments.find((doc) => same(doc.fileName, uri.fsPath))
      const line = current && row < current.lineCount ? current.lineAt(row).text : ''
      const col = Math.max(0, (d.column || 1) - 1)
      const char = line ? [...line].slice(0, col).join('').length : col
      const diagnostic = new vscode.Diagnostic(
        new vscode.Range(row, char, row, char + 1),
        `${d.field} · ${d.message}`,
        vscode.DiagnosticSeverity.Error,
      )
      diagnostic.source = 'SSRTOS'
      diagnostic.code = d.code
      this.collection.set(uri, [diagnostic])
    }
  }
  schedule(document: vscode.TextDocument, delay: number) {
    if (
      !vscode.workspace.isTrusted ||
      document.uri.scheme !== 'file' ||
      !files.includes(path.basename(document.fileName))
    )
      return
    if (!vscode.workspace.getConfiguration('ssrtos').get('validateOnSave', true)) return
    const folder = path.dirname(document.fileName)
    if (!projectAt(folder)) return
    const n = (this.sequence.get(folder) ?? 0) + 1
    this.sequence.set(folder, n)
    clearTimeout(this.pending.get(folder))
    this.pending.set(
      folder,
      setTimeout(() => {
        this.pending.delete(folder)
        this.check(folder, n).catch((e) => this.runner.output.appendLine('配置诊断 · ' + String(e)))
      }, delay),
    )
  }
  private async check(folder: string, sequence: number) {
    const snapshot = await this.runner.data(['editor', folder])
    if (this.sequence.get(folder) !== sequence) return
    let diagnostic = snapshot.diagnostic
    const open = vscode.workspace.textDocuments.filter(
      (d) =>
        d.isDirty && files.includes(path.basename(d.fileName)) && same(path.dirname(d.fileName), folder),
    )
    if (open.length) {
      for (const document of open)
        snapshot.raw[path.basename(document.fileName, '.toml')] = document.getText()
      const result = await this.runner.run(['draft', folder], {
        revision: snapshot.revision,
        raw: snapshot.raw,
      })
      diagnostic = result.diagnostic
    }
    if (this.sequence.get(folder) === sequence) this.publish(folder, diagnostic)
  }
  dispose() {
    for (const t of this.pending.values()) clearTimeout(t)
    this.pending.clear()
    this.sequence.clear()
    this.collection.dispose()
  }
}
