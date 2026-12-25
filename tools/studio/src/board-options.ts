import { Json } from './api'
import { tr } from './locale'
import { field, toggle } from './widgets'

export const boardOptions = () => ({
  hse_hz: '',
  hse_mode: '',
  lse_hz: '',
  lse_mode: '',
  vdd_min_mv: '',
  usb_power: '',
  pll_source: '',
  ldo: false,
  keep_clock: false,
})

export function boardInputs(board: Json) {
  const local = { local: true, render: true }
  return [
    field('HSE · Hz', board, 'hse_hz', { ...local, placeholder: '8000000' }),
    field('HSE', board, 'hse_mode', { ...local, choices: ['', 'crystal', 'bypass'] }),
    field('LSE · Hz', board, 'lse_hz', { ...local, placeholder: '32768' }),
    field('LSE', board, 'lse_mode', { ...local, choices: ['', 'crystal', 'bypass'] }),
    field('PLL', board, 'pll_source', { ...local, choices: ['', 'HSI', 'CSI', 'HSE'] }),
    field(tr('最低电压') + ' · mV', board, 'vdd_min_mv', { ...local, placeholder: '2700' }),
    field(tr('H7 USB 供电'), board, 'usb_power', {
      ...local,
      choices: ['', 'external', 'regulator'],
      choiceLabels: { external: tr('外部 3.3 V'), regulator: tr('片内 USB 稳压器') },
    }),
    toggle(tr('已确认 H7 的 LDO 接线'), board, 'ldo', '', local),
  ]
}
