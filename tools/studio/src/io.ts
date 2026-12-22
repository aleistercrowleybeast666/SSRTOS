import type { Device, Json } from './api'
import { tr } from './locale'
import { model, profile, protectedMode } from './state'
import { note, stack, toggle } from './widgets'

function setting(
  device: Device,
  key: string,
  label: string,
  detail: string,
  selected: boolean,
  disabled: boolean,
  enable?: () => void,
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
      }
    },
  })
}

function serialInput(d: Device, irq: number) {
  const active = d.settings.rx_irq === 1
  const inUse = model().hardware.devices.some(
    (other) => other !== d && other.settings.init === 1 && other.settings.rx_irq === 1,
  )
  const detail =
    inUse && !active
      ? tr('已有其他串口使用接收中断，请先关闭该选项。')
      : `IRQ ${irq} · ${tr('仅限一个串口。请启用权限检查并授予一个应用独占读权限。正常接线需分配 TX 和 RX。')}`
  return setting(
    d,
    'rx_irq',
    tr('接收中断'),
    detail,
    active,
    !active && (inUse || d.settings.init !== 1),
    () => {
      d.irq = irq
    },
  )
}

function steppedOptions(d: Device) {
  const adc = d.name.startsWith('ADC')
  const init = d.settings.init === 1
  const required = init && protectedMode()
  const active = d.settings.stepped === 1 || (required && d.settings.stepped === undefined)
  const clear = d.settings.bus_clear === 1
  return stack(
    setting(
      d,
      'stepped',
      adc ? tr('分步采样') : tr('分步传输'),
      adc
        ? tr('需周期节拍和设备权限检查。Protected 强制启用。收到 WOULD_BLOCK 后由同一线程重试同一通道。')
        : tr('需启用周期节拍和设备权限检查。Protected 强制使用分步传输。'),
      active,
      (!init && !active) || (required && active),
    ),
    d.name.startsWith('I2C')
      ? setting(
          d,
          'bus_clear',
          tr('恢复 I2C 总线'),
          tr('使用 GPIO 脉冲恢复总线，与分步传输互斥。'),
          clear,
          active && !clear,
        )
      : '',
  )
}

// Only offer controls for registered routes. Other settings remain editable
// as numbers so a draft for a different target can be repaired.
export function deviceOptions(d: Device, route?: Json) {
  const special = new Set(['init', 'vrefint', 'internal_pwm', 'read_blocks', 'nor_blocks', 'write_blocks'])
  const controls: string[] = []
  const driver = profile().driver
  const flags = (...names: string[]) =>
    names.every(
      (name) => d.settings[name] === undefined || d.settings[name] === 0 || d.settings[name] === 1,
    )
  if (
    route &&
    flags('stepped', 'bus_clear') &&
    ((['f103', 'f407'].includes(driver) && ['SPI1', 'I2C1', 'I2C2'].includes(d.name)) ||
      (['f103', 'f407', 'g474', 'h743'].includes(driver) && ['ADC1', 'ADC3'].includes(d.name)))
  ) {
    special.add('stepped')
    if (d.name.startsWith('I2C')) special.add('bus_clear')
    controls.push(steppedOptions(d))
  }
  if (
    route &&
    flags('rx_irq') &&
    ['f103', 'f407', 'g474', 'h743'].includes(driver) &&
    ['USART1', 'USART2'].includes(d.name) &&
    Number.isInteger(route.irq)
  ) {
    special.add('rx_irq')
    controls.push(serialInput(d, route.irq))
  }
  if (d.settings.internal_test === 1)
    controls.push(note(tr('当前使用芯片内部测试路径。连接外部硬件前请按目标手册恢复引脚和设备配置。')))
  return { special, controls }
}
