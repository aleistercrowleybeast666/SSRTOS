import type { Device, Json } from './api'
import { tr } from './locale'
import { profile, protectedMode } from './state'
import { note, toggle } from './widgets'
import { refreshRanks } from './adc-order'
import { parameters, reference } from './io-options'
import { dmaControls, hasDma } from './io-dma'

function setting(
  device: Device,
  key: string,
  label: string,
  detail: string,
  selected: boolean,
  disabled: boolean,
  enable?: () => void,
  disable?: () => void,
) {
  return toggle(label, { [key]: selected }, key, detail, {
    disabled,
    render: true,
    onChange: (active: boolean) => {
      if (active) {
        device.settings[key] = 1
        enable?.()
      } else {
        // Omit an unselected optional flag. In Protected, stepped defaults to
        // enabled and an explicit zero must be diagnosed by the CLI.
        delete device.settings[key]
        disable?.()
      }
    },
  })
}

function routedBus(d: Device) {
  if (!['f103', 'f407'].includes(profile().driver) || hasDma(d)) return true
  const old: Record<string, string[]> = {
    SPI1: ['PA4', 'PA5', 'PA6', 'PA7'],
    I2C1: ['PB6', 'PB7'],
    I2C2: ['PB10', 'PB11'],
  }
  return (
    !old[d.name] ||
    d.pins.some((p) => !old[d.name].includes(p)) ||
    Object.keys(d.settings).some(
      (k) => !['init', 'stepped', 'mode', 'bus_clear', 'internal_test'].includes(k),
    )
  )
}

export function deviceOptions(d: Device, route?: Json) {
  const special = new Set([
    'init',
    'internal_pwm',
    'read_blocks',
    'nor_blocks',
    'write_blocks',
    'max_blocks',
    'idma',
    'bus_width',
    'card_hz',
  ])
  const controls: string[] = []
  const o = d.settings,
    active = o.init === 1,
    dma = hasDma(d)
  const binary = (key: string) => o[key] === undefined || o[key] === 1 || o[key] === 0
  if (reference(d.name)) special.add('vrefint')
  const option = (
    key: string,
    title: string,
    help: string,
    disabled = false,
    enable?: () => void,
    disable?: () => void,
  ) => {
    if (!binary(key)) return
    special.add(key)
    controls.push(
      setting(d, key, title, help, o[key] === 1, o[key] !== 1 && (!active || disabled), enable, disable),
    )
  }
  const i2c = d.name.startsWith('I2C'),
    bus = i2c || d.name.startsWith('SPI'),
    adc = d.name.startsWith('ADC')
  if (route && adc) {
    if (o.scan === 1) {
      const sync = () => refreshRanks(d, route)
      const a = route.adc
      if (a?.temperature != null)
        option(
          'temperature',
          tr('片内温度') + ' · CH' + a.temperature,
          tr('返回原始码值。按芯片校准数据换算温度。'),
          a.shared && o.vbat === 1,
          sync,
          sync,
        )
      if (a?.vbat != null)
        option(
          'vbat',
          'VBAT · CH' + a.vbat,
          tr('分压器在运行期间保持开启，会增加电池负载。'),
          a.shared && (o.temperature === 1 || o.vrefint === 1),
          sync,
          sync,
        )
      if (a?.shared) controls.push(note(tr('本型号使用复用输入。VBAT 与片内温度、VREFINT 不能同时开启。')))
    }
    if (!binary('scan') || o.scan === 0) controls.push(note(tr('取消扫描时请删除 scan 键。'), 'warn'))
    else {
      special.add('scan')
      controls.push(
        setting(
          d,
          'scan',
          tr('规则组扫描'),
          tr('多通道、DMA 及扩展采样配置需要扫描。'),
          o.scan === 1,
          (active && route.adc?.scan_required && o.scan === 1) || (!active && o.scan !== 1),
          () => {
            delete o.stepped
          },
        ),
      )
    }
  }
  if (
    route &&
    (bus || (adc && o.scan !== 1 && !route.adc?.scan_required && reference(d.name))) &&
    binary('stepped')
  ) {
    const required = active && (protectedMode() || (bus && routedBus(d)))
    const staged = o.stepped === 1 || (required && o.stepped === undefined)
    special.add('stepped')
    controls.push(
      setting(
        d,
        'stepped',
        adc ? tr('分步采样') : tr('分步传输'),
        adc
          ? tr('需周期节拍和设备权限检查。Protected 强制启用。收到 WOULD_BLOCK 后由同一线程重试同一通道。')
          : tr('需周期节拍和权限检查。Protected 和扩展总线配置强制分步。'),
        staged,
        (!active && !staged) || (required && staged),
      ),
    )
    if (i2c) {
      option(
        'single_master',
        tr('独占单主总线恢复'),
        tr('需确认总线为单主，并独占授权 manage 端点 0。恢复由应用显式发起。'),
        false,
        () => {
          o.bus_clear = 1
        },
        () => {
          delete o.bus_clear
        },
      )
      if (o.single_master === 1 && o.bus_clear === 1) special.add('bus_clear')
      else
        option(
          'bus_clear',
          tr('恢复 I2C 总线'),
          tr('使用 GPIO 脉冲恢复总线，与分步传输互斥。'),
          staged && o.single_master !== 1,
        )
    }
    if (bus && Number.isInteger(route.irq))
      option('event_irq', tr('事件中断'), tr('启用 SPI 或 I²C 事件推进，与 DMA 互斥。'), dma, () => {
        d.irq = route.irq
      })
  }
  if (route && /^(US?ART|LPUART)\d+$/.test(d.name) && Number.isInteger(route.irq)) {
    option(
      'event_irq',
      tr('中断收发'),
      tr('独占串口，普通请求收发共 64 字节。与接收队列、DMA 和 LIN 互斥。'),
      dma || !!d.dma || !!o.rx_irq || !!o.lin,
      () => {
        d.irq = route.irq
      },
    )
    option(
      'rx_irq',
      tr('接收中断'),
      'IRQ ' + route.irq + ' · ' + tr('每路串口独立配置。启用权限检查并为该实例授予独占读权限。'),
      !!o.dma_rx || !!o.event_irq || o.direction === 1 || o.data_bits === 9,
      () => {
        d.irq = route.irq
      },
    )
    option(
      'idle',
      'IDLE',
      o.event_irq
        ? tr('中断收发时，空闲可提前结束非空接收。仍须等待发送完成。')
        : tr('接收中断或 DMA RX 可用。环形模式在空闲时短暂停止 RX DMA，读取不足半区的数据。'),
      !!d.dma || o.direction === 1 || (!o.rx_irq && !o.dma_rx && !o.event_irq),
    )
  }
  if (d.settings.internal_test === 1)
    controls.push(note(tr('当前使用芯片内部测试路径。连接外部硬件前请按目标手册恢复引脚和设备配置。')))
  controls.unshift(parameters(d, route, special))
  if (route) controls.push(dmaControls(d, special))
  return { special, controls }
}
