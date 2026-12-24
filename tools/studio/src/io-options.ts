import type { Device, Json } from './api'
import { tr } from './locale'
import { scanOrder } from './adc-order'
import { model, profile, state } from './state'
import { esc, field, grid, note, stack } from './widgets'

type Options = number[] | Record<number, string>

export function reference(name: string) {
  return state.catalog.devices[model().hardware.mcu]?.[name]?.adc?.vref != null
}

function timerChannels(
  d: Device,
  count: number,
  f: (key: string, label: string, choices?: Options) => string,
) {
  const o = d.settings,
    channels = []
  const set = (key: string, mask: number, on: boolean) => {
    const next = on ? o[key] | mask : o[key] & ~mask
    if (next) o[key] = next
    else delete o[key]
  }
  for (let i = 0; i < count; i++) {
    const bit = 1 << i,
      n = i + 1,
      name = 'CH' + n,
      pair = (i ^ 1) + 1
    const enc = o.encoder === 1 && i < 2
    const role = enc
      ? 'encoder'
      : o.pwm & bit
        ? o.pwm2 & bit
          ? 'pwm2'
          : 'pwm'
        : o.compare & bit
          ? 'compare'
          : o.capture & bit
            ? o.indirect & bit
              ? 'paired'
              : 'capture'
            : 'off'
    const labels: Record<string, string> = {
      off: tr('关闭通道'),
      pwm: 'PWM1',
      pwm2: 'PWM2',
      compare: tr('翻转比较'),
      capture: tr('直接捕获') + ' TI' + n,
    }
    if (count > 1) labels.paired = tr('间接捕获') + ' TI' + pair
    if (enc) labels.encoder = tr('编码器') + ' TI' + n
    const key = 'timerRole' + n
    const entry = field(name, { [key]: role }, key, {
      choices: Object.keys(labels),
      choiceLabels: labels,
      render: true,
      disabled: !!o.encoder,
      onChange(v: string) {
        const capture = v === 'capture' || v === 'paired',
          pwm = v === 'pwm' || v === 'pwm2'
        set('capture', bit, capture)
        set('indirect', bit, v === 'paired')
        set('pwm', bit, pwm)
        set('pwm2', bit, v === 'pwm2')
        set('compare', bit, v === 'compare')
        if (!capture) {
          set('both_edges', bit, false)
          set('falling', bit, false)
          delete o['ic' + n + '_filter']
          delete o['ic' + n + '_div']
        }
        if (!pwm && v !== 'compare') set('active_low', bit, false)
      },
    })
    const controls = [entry]
    const filter = 'ic' + n + '_filter',
      div = 'ic' + n + '_div'
    if (enc || o.capture & bit) {
      const edge = 'timerEdge' + n
      const choices: Record<string, string> = { rising: tr('上升沿'), falling: tr('下降沿') }
      if (!enc && profile().driver !== 'f103') choices.both = tr('双边沿')
      controls.push(
        field(
          name + ' · ' + tr('边沿'),
          { [edge]: o.both_edges & bit ? 'both' : o.falling & bit ? 'falling' : 'rising' },
          edge,
          {
            choices: Object.keys(choices),
            choiceLabels: choices,
            render: true,
            onChange(v: string) {
              set('falling', bit, v === 'falling')
              set('both_edges', bit, v === 'both')
            },
          },
        ),
      )
    }
    if (enc || o.capture & bit || o[filter] != null)
      controls.push(
        f(
          filter,
          name + ' · ICxF',
          Array.from({ length: 16 }, (_, j) => j),
        ),
      )
    if (o.capture & bit || o[div] != null) controls.push(f(div, name + ' · ICxPSC', [1, 2, 4, 8]))
    channels.push(grid(...controls))
  }
  return stack(...channels)
}

function spiSelects(
  d: Device,
  f: (key: string, title: string, choices: Options) => string,
  legacy: boolean,
  bits: number,
) {
  const hw = model().hardware
  const signal = (n: number) => d.name + '_CS' + (n || '')
  const current = Array.from({ length: 8 }, (_, i) => d.pins.find((pin) => hw.pins[pin] === signal(i)))
  const next = Math.min(
    7,
    current.reduce(
      (max, p, i) => (p || Object.keys(d.settings).some((k) => k.startsWith('cs' + i + '_')) ? i + 1 : max),
      0,
    ),
  )
  const free: string[] = []
  for (let bank = 0; bank < (profile().gpio?.length ?? 0); bank++) {
    for (let i = 0; i < 16; i++) {
      const pin = 'P' + String.fromCharCode(65 + bank) + i
      if (
        (profile().gpio?.[bank] ?? 0) & (1 << i) &&
        !Object.hasOwn(hw.pins, pin) &&
        pin !== 'PA13' &&
        pin !== 'PA14'
      )
        free.push(pin)
    }
  }
  if (d.settings.hw_cs === 1 && next <= 1)
    return note(tr('硬件 NSS 仅支持端点 0。请在引脚列表选择对应的复用脚。'))
  const rows = []
  for (let i = 0; i <= next; i++) {
    const prev = current[i],
      key = 'cs' + i + '_pad',
      prefix = 'cs' + i + '_'
    const port = field(signal(i) + ' · ' + tr('端点') + ' ' + i, { [key]: prev ?? '' }, key, {
      choices: ['', ...free],
      render: true,
      onChange(value: string) {
        if (prev) {
          d.pins = d.pins.filter((pin) => pin !== prev)
          delete hw.pins[prev]
        }
        if (value) {
          d.pins.push(value)
          hw.pins[value] = signal(i)
        }
      },
    })
    const hasSettings = Object.keys(d.settings).some((k) => k.startsWith(prefix))
    if (!i || (!prev && !hasSettings)) rows.push(port)
    else
      rows.push(
        grid(
          port,
          f(prefix + 'mode', tr('SPI 模式'), [0, 1, 2, 3]),
          f(prefix + 'divider', tr('分频'), [2, 4, 8, 16, 32, 64, 128, 256]),
          f(
            prefix + 'data_bits',
            tr('数据位'),
            legacy ? [8, 16] : Array.from({ length: bits - 3 }, (_, n) => n + 4),
          ),
          f(prefix + 'lsb_first', tr('位序'), { 0: 'MSB', 1: 'LSB' }),
        ),
      )
  }
  return stack(
    note(tr('低有效软件片选按端点 0–7 连续分配。空白参数沿用总线设置。请在资源权限中单独核对端点范围。')),
    ...rows,
  )
}

export function parameters(d: Device, route: Json | undefined, special: Set<string>) {
  const name = d.name,
    driver = profile().driver,
    o = d.settings
  const legacy = driver === 'f103' || driver === 'f407'
  const content: string[] = []
  const f = (key: string, title = '', choices?: Options, render = false) => {
    special.add(key)
    const values = Array.isArray(choices) ? choices.map(String) : choices && Object.keys(choices)
    const labels = choices && !Array.isArray(choices) ? choices : undefined
    return field(title || key, { [key]: o[key] ?? null }, key, {
      type: 'nullable',
      choices: values && ['', ...values],
      choiceLabels: labels,
      title: title ? title + ' · ' + key : key,
      placeholder: tr('默认'),
      render,
      onChange(n: number | null) {
        if (n === null) delete o[key]
        else o[key] = n
      },
    })
  }
  const flags = [0, 1]
  const fields = (keys: string) => keys.split(' ').map((k) => f(k))
  if (/^GPIO[A-Z]$/.test(name)) {
    content.push(
      note(tr('掩码按引脚号置位，例如 5 代表引脚 0 和 2。EXTI 需独占输入。')),
      grid(
        ...fields('pull_up pull_down open_drain initial_high rising falling'),
        f('speed', tr('默认速度'), driver === 'f103' ? [0, 1, 2] : [0, 1, 2, 3]),
        ...fields('speed_low speed_medium speed_high'),
        driver === 'f103' ? '' : f('speed_very_high'),
      ),
    )
  } else if (name === 'USB') {
    if (driver === 'h743')
      content.push(f('usb_regulator', tr('H7 USB 供电'), { 0: tr('外部 3.3 V'), 1: tr('片内 USB 稳压器') }))
    content.push(note(tr('仅支持全速设备模式。PA11 接 D−，PA12 接 D+。应用检查 VBUS 后再连接。')))
    if (driver === 'c071')
      content.push(note(tr('USB 使用独立 HSIUSB48 和 SOF 校准，或外部 48 MHz HSE。APB 至少 16 MHz。')))
    else if (driver !== 'g474') content.push(note(tr('时钟树应使用 PLL_HSE，USB 选择 48 MHz 输出。')))
  } else if (!route) return ''
  else if (/^(US?ART|LPUART)\d+$/.test(name)) {
    content.push(
      grid(
        f('baud', tr('波特率')),
        f('direction', tr('收发方向'), { 1: 'TX', 2: 'RX', 3: 'TX + RX' }, true),
        f('single_wire', tr('单线半双工'), flags, true),
        f('data_bits', tr('数据位'), [7, 8, 9], true),
        f('parity', tr('校验'), { 0: tr('无校验'), 1: tr('偶校验'), 2: tr('奇校验') }),
        f('stop_bits', tr('停止位'), [1, 2]),
        ...(legacy ? [] : [f('prescaler', tr('串口预分频'), [1, 2, 4, 6, 8, 10, 12, 16, 32, 64, 128, 256])]),
        ...(name === 'LPUART1' ? [] : [f('oversampling', tr('过采样'), driver === 'f103' ? [16] : [8, 16])]),
      ),
      note(tr('9 位载荷不带校验，轮询用整字，事件中断和 DMA 用小端双字节。字节接收中断只支持 7 或 8 位。')),
      grid(
        ...(Object.values(route.pins).some((v) => String(v).endsWith('_RTS'))
          ? [
              f('hw_flow', tr('硬件流控'), { 0: tr('关闭'), 1: 'RTS', 2: 'CTS', 3: 'RTS + CTS' }),
              ...(legacy
                ? []
                : [f('rs485', 'RS-485 DE', { 0: tr('关闭'), 1: tr('高有效'), 2: tr('低有效') }, true)]),
            ]
          : []),
        ...(!legacy && o.rs485
          ? [f('de_assert', tr('DE 提前采样数')), f('de_release', tr('DE 延后采样数'))]
          : []),
        ...(name === 'LPUART1' ? [] : [f('lin', tr('LIN 间隔位检测'), [0, 10, 11])]),
        f('tx_complete', tr('查询本地发送完成'), flags),
      ),
      ...(driver === 'f103'
        ? []
        : [
            grid(
              ...(legacy
                ? []
                : [
                    f('swap', tr('交换 TX/RX 引脚'), flags, true),
                    f('tx_invert', tr('TX 电平反相'), flags),
                    f('rx_invert', tr('RX 电平反相'), flags),
                    f('data_invert', tr('数据反相'), flags),
                    f('msb_first', tr('位序'), { 0: 'LSB', 1: 'MSB' }),
                  ]),
              ...(name === 'LPUART1' ? [] : [f('one_bit', tr('单点采样'), flags)]),
            ),
          ]),
      o.single_wire
        ? note(tr('只分配 TX 脚，使用开漏与外部上拉。中断事务先发后收，DMA 每次只能选择一个方向。'))
        : '',
      o.swap ? note(tr('引脚仍按芯片复用名称选择。交换后，TX 从 RX 脚发出，RX 从 TX 脚接收。')) : '',
      name === 'LPUART1' ? note(tr('低功耗串口默认自动选择预分频。使用 LSE 时请先降低波特率。')) : '',
      o.rs485 ? note(tr('DE 使用 RTS 复用引脚。延时单位为过采样周期，取值 0–31。')) : '',
      o.lin ? note(tr('LIN 使用 8N1、16 倍采样、轮询收发。协议和校验由应用提供。')) : '',
    )
  } else if (name.startsWith('SPI')) {
    const bits = driver === 'h743' && /^SPI[123]$/.test(name) ? 32 : 16
    content.push(
      grid(
        f('slave', tr('SPI 角色'), { 0: tr('主机'), 1: tr('从机（实验性）') }, true),
        f('mode', tr('SPI 模式'), [0, 1, 2, 3]),
        ...(o.slave !== 1 || o.divider != null
          ? [f('divider', tr('分频'), [2, 4, 8, 16, 32, 64, 128, 256], true)]
          : []),
        f(
          'data_bits',
          tr('数据位'),
          legacy ? [8, 16] : Array.from({ length: bits - 3 }, (_, i) => i + 4),
          true,
        ),
        f('lsb_first', tr('位序'), { 0: 'MSB', 1: 'LSB' }, true),
        f('hw_cs', tr('片选'), { 0: tr('软件'), 1: o.slave === 1 ? tr('硬件 NSS 输入') : tr('硬件') }, true),
        ...(model().system.mode === 'Standard' || o.no_cs
          ? [f('no_cs', tr('片选由应用管理'), flags, true)]
          : []),
        f('half_duplex', tr('双工'), { 0: tr('全双工'), 1: tr('半双工') }, true),
        ...(driver !== 'f103' && (!o.slave || o.ti_mode)
          ? [f('ti_mode', tr('帧格式'), { 0: 'Motorola', 1: 'TI' }, true)]
          : []),
        ...(!legacy && (!o.slave || o.nss_pulse) ? [f('nss_pulse', tr('帧间 NSS 脉冲'), flags, true)] : []),
        ...(driver === 'h743' ? [f('io_swap', tr('交换 MISO 与 MOSI'), flags, true)] : []),
        ...(driver === 'h743' && (!o.slave || o.keep_io != null || o.nss_high || o.ss_idle || o.data_idle)
          ? [
              f('nss_high', tr('NSS 有效电平'), { 0: tr('低有效'), 1: tr('高有效') }),
              f('keep_io', tr('空闲保持复用输出'), flags),
              f(
                'ss_idle',
                tr('片选建立周期'),
                Array.from({ length: 16 }, (_, i) => i),
              ),
              f(
                'data_idle',
                tr('帧间空闲周期'),
                Array.from({ length: 16 }, (_, i) => i),
              ),
            ]
          : []),
      ),
      o.ti_mode ? note(tr('TI 帧由硬件产生同步脉冲。请选择硬件片选、全双工、MSB 和模式 0。')) : '',
      o.nss_pulse
        ? note(
            driver === 'h743'
              ? tr('硬件帧间脉冲需要至少两个帧间空闲周期。')
              : tr('帧间脉冲需要硬件片选和模式 0 或 2。'),
          )
        : '',
      o.slave === 1
        ? note(
            tr(
              '从机由外部提供 SCK。选择硬件 NSS 输入、全双工，清空分频。接收和发送等长，提交成功后才允许对端选中。',
            ),
          )
        : '',
      o.half_duplex && !o.slave
        ? note(
            driver === 'h743'
              ? tr('单线模式无需 MISO，每笔只选一个方向。可独立启用 DMA 发送或接收。')
              : tr('单线主机只发送。不分配 MISO，DMA 仅启用 TX 和写权限。'),
          )
        : '',
      o.no_cs
        ? note(tr('仅 Standard。移除 NSS 和托管片选，应用负责释放外部片选。'))
        : o.slave === 1 && !Object.keys(o).some((k) => /^cs[0-7]_/.test(k))
          ? ''
          : spiSelects(d, f, legacy, bits),
    )
  } else if (name.startsWith('I2C')) {
    content.push(
      note(
        legacy
          ? tr('I²C 支持 10–400 kHz。')
          : tr('原生 I²C 支持 10–1000 kHz。超过 400 kHz 需 Fast-mode Plus，升降时间均不超过 120 ns。'),
      ),
      grid(
        f('address_bits', tr('从机地址位数'), [7, 10], true),
        f('slave_address', tr('本机从地址（留空作主机）'), undefined, true),
        f('speed_hz', tr('速率 (Hz)'), undefined, true),
        f('rise_ns', tr('上升时间 (ns)'), undefined, true),
        f('fall_ns', tr('下降时间 (ns)'), undefined, true),
        ...(legacy ? [f('duty_cycle', tr('快速模式低高时间比'), { 2: '2:1', 16: '16:9' })] : []),
        ...(profile().i2c_filter
          ? [
              f('analog_filter', tr('模拟滤波'), { 0: tr('关闭'), 1: tr('开启') }, true),
              f(
                'digital_filter',
                tr('数字滤波周期'),
                Array.from({ length: 16 }, (_, i) => i),
                true,
              ),
            ]
          : []),
      ),
      o.slave_address !== undefined
        ? note(tr('实验性从机。仅支持 8–119 的单一独占地址，预装应答后等待对端。不支持 DMA 或总线恢复。'))
        : '',
      profile().i2c_filter
        ? note(tr('滤波设置影响时序。Fast-mode Plus 默认仅用数字滤波，其余模式默认启用模拟滤波。'))
        : '',
      o.analog_filter === 0 && (o.digital_filter ?? ((o.speed_hz ?? 0) > 400000 ? 1 : 0)) === 0
        ? note(tr('两种滤波均关闭。请核对外部抗干扰要求。'))
        : '',
    )
  } else if (/^DAC[1-4]?$/.test(name)) {
    const onlyInside = ['DAC3', 'DAC4'].includes(name)
    const mask = name === 'DAC2' ? [0, 1] : [0, 1, 2, 3]
    content.push(
      note(
        tr('DAC 同步输出，码值 0–4095。掩码 1 为第一路，2 为第二路，3 为两路。') +
          (onlyInside ? ' ' + tr('此实例只连接片内通道。') : ''),
      ),
      grid(
        ...(driver === 'f407' ? [] : [f('internal_mask', tr('片内连接掩码'), mask)]),
        ...(onlyInside ? [] : [f('unbuffered_mask', tr('关闭缓冲掩码'), mask)]),
        f('initial1', tr('通道 1 初值')),
        ...(name === 'DAC2' ? [] : [f('initial2', tr('通道 2 初值'))]),
        f('reset_on_stop', tr('应用停止时恢复初值'), flags),
      ),
    )
  } else if (name.startsWith('ADC') && o.scan === 1) {
    const times: Options = Object.fromEntries(
      (route.adc?.sample_cycles ?? []).map((t: string, i: number) => [i, i + ' · ' + t + ' ' + tr('周期数')]),
    )
    const limit = route.adc?.oversample_max ?? 1
    const channels = d.pins.map((p) => route.pins[p]?.match(/_INP?(\d+)$/)?.[1]).filter(Boolean)
    content.push(
      scanOrder(d, route, special),
      ...(limit > 1
        ? [
            grid(
              f(
                'oversample',
                tr('每个样本的转换次数') + ' (1–' + limit + ')',
                limit === 256 ? [1, 2, 4, 8, 16, 32, 64, 128, 256] : undefined,
              ),
              f(
                'oversample_shift',
                tr('累加后右移位数'),
                Array.from({ length: route.adc?.shift_max + 1 }, (_, i) => i),
              ),
            ),
            note(
              tr(
                '1 或留空表示关闭。2 的幂次默认取平均值，其他倍率需要填写右移位数。请预留每次转换所需的时间。',
              ),
            ),
          ]
        : []),
      grid(
        f('resolution', tr('分辨率'), route.adc?.resolutions),
        f('trigger_tim', tr('触发源'), { 0: tr('软件'), 3: 'TIM3 TRGO + DMA' }),
        f('sample_code', tr('采样时间编码'), times),
        ...Array.from(new Set<string>(channels)).map((ch) => f('sample_ch' + ch, 'CH' + ch, times)),
      ),
    )
  } else if (name === 'DMA2D') {
    const bytes = (o.width ?? 0) * (o.height ?? 0) * 2
    content.push(
      note(tr('端点 0 需独占读、写与 DMA。首次访问及取消后先填满画面。')),
      grid(f('width', tr('宽度（像素）'), undefined, true), f('height', tr('高度（像素）'), undefined, true)),
      note(
        'RGB565 · AXI SRAM · ' + bytes + ' B · ' + tr('边长 1–1024，容量为 32 字节的倍数，最多 256 KiB。'),
      ),
    )
  } else if (/^LPTIM[1-5]$/.test(name)) {
    content.push(
      note(tr('内部时钟计时。为该实例的端点 0 分配独占读写。需唤醒线程时开启线程通知并使用周期节拍。')),
      grid(
        f('prescaler', tr('低功耗定时器分频'), [1, 2, 4, 8, 16, 32, 64, 128]),
        f('counts', tr('默认计数 (2–65536)')),
      ),
      note(tr('计数按输入时钟分频后计算。请求的租期使用系统 tick，包含装载与运行时间。')),
    )
  } else if (/^TIM\d+$/.test(name)) {
    const n = Number(name.slice(3))
    const count = [6, 7].includes(n)
      ? 0
      : [10, 11, 13, 14, 16, 17].includes(n)
        ? 1
        : [9, 12, 15].includes(n)
          ? 2
          : 4
    const advanced = [1, 8, 15, 16, 17, 20].includes(n)
    content.push(
      profile().budget_timer?.[0] === name
        ? note(tr('Protected 保留预算定时器') + ' ' + name + ' · IRQ ' + profile().budget_timer?.[1])
        : '',
      note(
        tr(
          '微秒、频率、纳秒和周期计数只填一种。仅微秒模式的比较和捕获值使用 µs，其余均用计数。PSC 仅配合周期计数。',
        ) + (count ? ' ' + tr('可用通道数') + ' ' + count : ' ' + tr('基础计数器')),
      ),
      grid(
        f('period_us', tr('周期 (µs)')),
        f('frequency_hz', tr('计数周期频率 (Hz)')),
        f('period_ns', tr('周期 (ns)')),
        f('period_counts', tr('周期计数')),
        f('prescaler', 'PSC'),
        count ? f('clock_divider', 'CKD', [1, 2, 4]) : '',
        count === 4
          ? f('counter_mode', tr('计数方式'), {
              0: tr('向上'),
              1: tr('向下'),
              2: 'Center 1',
              3: 'Center 2',
              4: 'Center 3',
            })
          : '',
        count === 4 ? f('encoder', tr('编码器'), flags, true) : '',
        count === 4 && o.encoder
          ? f('encoder_input', tr('编码器输入'), { 1: 'TI1', 2: 'TI2', 3: 'TI12' })
          : '',
        count >= 2 ? f('one_pulse', tr('单脉冲'), flags) : '',
        name === 'TIM3' ? f('trgo', 'TRGO', flags) : '',
        ...(advanced ? fields('complementary deadtime_ticks n_active_low repetition') : []),
      ),
      `<div class="note" data-timer-plan="${esc(name)}" aria-live="polite" hidden></div>`,
      count
        ? note(
            tr(
              '按通道选择功能，再分配对应引脚。间接捕获使用配对输入脚。ICxF 留空时沿用 input_filter，ICxPSC 为每几次事件捕获一次。',
            ),
          )
        : '',
      count ? timerChannels(d, count, f) : '',
      count
        ? `<details data-id="tim-masks-${esc(name)}"><summary>${esc(tr('通道掩码与极性'))}</summary>${grid(
            ...'pwm pwm2 capture compare indirect falling both_edges input_filter active_low'
              .split(' ')
              .filter((k) => k !== 'both_edges' || driver !== 'f103' || o[k] != null)
              .map((k) => f(k, '', undefined, true)),
          )}</details>`
        : '',
      count ? note(tr('通道掩码按 CH1 至 CH4 对应位 0 至 3。编码器使用 CH1 和 CH2，周期单位为计数。')) : '',
      advanced ? note(tr('死区按 tDTS 计数。超过 127 后仅接受硬件能精确表示的值。')) : '',
    )
  } else if (name === 'RTC') {
    content.push(grid(f('allow_set', tr('允许设置日历'), flags)))
  } else if (name === 'IWDG' || name === 'WWDG') {
    content.push(
      grid(
        f('manual', tr('手动喂狗'), flags),
        ...fields('prescaler reload'),
        name === 'WWDG' ? f('window') : '',
      ),
    )
  } else if (/^(FD)?CAN\d+$/.test(name)) {
    const fd = name.startsWith('FD')
    content.push(
      grid(
        f('external', tr('总线连接'), { 0: tr('内部回环'), 1: tr('外部总线') }),
        f('tx_mode', tr('发送策略'), { 0: tr('单次发送'), 1: tr('硬件自动重发'), 2: tr('有界重试') }),
        f('retry_limit', tr('重试次数')),
        f('timeout_ticks', tr('超时节拍')),
        f('tx_priority', 'tx_priority', flags),
      ),
      note(
        tr(
          '外部常规通信建议显式选择自动重发并设置超时。保留默认值沿用旧配置。发送完成不代表对方应用已处理。',
        ),
      ),
      grid(
        f('bitrate', tr('仲裁速率 (bit/s)')),
        f('sample_point', tr('采样点 (‰)')),
        ...fields('prescaler seg1 seg2 sjw'),
      ),
      note(tr('过滤器按 ID 和掩码配置。扩展帧在 ID 的第 31 位置 1。')),
      grid(...fields('rx_id rx_mask rx_fifo rx2_id rx2_mask rx2_fifo')),
    )
    if (fd)
      content.push(
        grid(
          f('fd', 'CAN FD', flags),
          f('brs', 'BRS', flags),
          ...fields(
            'data_bitrate data_sample_point data_prescaler data_seg1 data_seg2 data_sjw tdc_offset tdc_filter',
          ),
        ),
      )
  }
  const serial = /^(US?ART|LPUART)\d+$/.test(name)
  const bus = /^(SPI|I2C)\d+$/.test(name)
  const mapped = !d.dma && o.internal_test !== 1 && o.init === 1
  const burst = o.dma_tx === 1 || o.dma_rx === 1
  const tx = burst ? o.dma_tx === 1 : !serial || o.direction !== 2
  const rx = burst
    ? o.dma_rx === 1 && !o.dma_circular
    : serial
      ? o.direction !== 1
      : !o.half_duplex || driver === 'h743'
  const available = mapped && (tx || rx) && (bus || (serial && (burst || o.event_irq === 1)))
  if (available || o.frame_bytes !== undefined) {
    const n = o.frame_bytes
    content.push(
      grid(f('frame_bytes', tr('长帧容量（每方向字节）'), undefined, true)),
      note(tr('留空沿用普通请求。长帧可设 65–4096 字节，应用每次传递最多 64 字节。')),
    )
    if (!available) content.push(note(tr('请先启用原生分步模式、事件中断或非循环 DMA。')))
    else if (n >= 65 && n <= 4096) {
      const lanes = [tx ? 'TX' : '', rx ? 'RX' : ''].filter(Boolean)
      content.push(
        note(
          tr('额外缓冲区') + ' · ' + lanes.join(' + ') + ' · ' + Math.ceil(n / 32) * 32 * lanes.length + ' B',
        ),
      )
      content.push(note(tr('长帧占用整个事务的超时额度。循环接收沿用原缓冲区。')))
    }
  }
  if (!content.length) return ''
  return (
    '<details data-id="parameters-' +
    esc(name) +
    '"><summary>' +
    esc(tr('实例参数')) +
    '</summary>' +
    stack(...content) +
    '</details>'
  )
}
