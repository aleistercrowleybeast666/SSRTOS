import mark from '../../../website/mark.svg'

// Original 24-unit stroked paths used by both app hosts.
const paths: Record<string, string> = {
  bus: 'M3 12h18M6 6v6m6 0v6m6-12v6M4 4h4v2H4zM16 4h4v2h-4zM10 18h4v2h-4z',
  arrange: 'M3 4h7v5H3zM14 15h7v5h-7zM6 9v6q0 2 2 2h6M14 6h5v5',
  details: 'M3 4h18v16H3zM14 4v16M17 8h1m-1 4h1',
  chip: 'M6 5h12q1 0 1 1v12q0 1-1 1H6q-1 0-1-1V6q0-1 1-1M9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3',
  circuit: 'M4 4h6v6H4zM14 14h6v6h-6zM10 7h5q3 0 3 3v4M7 10v7h3M4 17h1M18 4v1',
  kernel: 'M12 3 2 8l10 5 10-5zM3 12l9 5 9-5M3 16l9 5 9-5',
  apps: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  wire: 'M2 9h6v6H2zM16 3h6v6h-6zM16 15h6v6h-6zM8 12h4V6h4m-4 6v6h4',
  lock: 'M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2M8 10V7a4 4 0 1 1 8 0v3m-4 4v3',
  time: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2',
  service: 'M4 6h5M15 6h5M4 12h10m5 0h1M4 18h2m5 0h9M9 4h5v4H9zM14 10h5v4h-5zM6 16h5v4H6z',
  build: 'M3 18 13 8M8 4l3-2 9 9-3 3-4-4M6 15l3 3-4 4-3-3z',
  shield: 'M12 2 4 5v6c0 6 3 9 8 11 5-2 8-5 8-11V5zM8 12l3 3 5-6',
  bar: 'M4 3v17h17M8 15v-4m5 4V6m5 9V9',
  debug: 'M3 4h18v16H3zM7 9l3 3-3 3m6 0h4',
  file: 'M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h6',
  open: 'M3 17V5h7l2 3h8v3M3 19l2-8h17l-3 8H3z',
  new: 'M12 5v14M5 12h14',
  close: 'm6 6 12 12M6 18 18 6',
  save: 'M4 3h12l4 4v14H4zM8 3v6h8V3M8 21v-7h8v7',
  check: 'm4 12 5 5L20 6',
  run: 'm7 4 13 8L7 20z',
  trash: 'M4 6h16M9 3h6M6 6l1 15h10l1-15m-8 4v7m4-7v7',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  next: 'm9 6 6 6-6 6',
  back: 'M19 12H5m6 6-6-6 6-6',
  reset: 'M4 11a8 8 0 1 1 2 7m-2-14v7h7',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  zoomIn: 'M3 10a7 7 0 1 1 14 0 7 7 0 1 1-14 0M15 15l6 6M7 10h6M10 7v6',
  zoomOut: 'M3 10a7 7 0 1 1 14 0 7 7 0 1 1-14 0M15 15l6 6M7 10h6',
  search: 'M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  sun: 'M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5',
  moon: 'M20.8 14.5A9 9 0 0 1 9.5 3.2a9 9 0 1 0 11.3 11.3Z',
  menu: 'M4 6h16M4 12h16M4 18h16',
  dot: 'M9 12a3 3 0 1 1 6 0 3 3 0 1 1-6 0',
  pulse: 'M2 12h5l3-8 4 16 3-8h5',
  stop: 'M6 6h12v12H6z',
  info: 'M3 12a9 9 0 1 1 18 0 9 9 0 1 1-18 0M12 11v6M12 7v.5',
  warn: 'M12 3 2 21h20zM12 10v4m0 3v.5',
  layout: 'M3 4h18v16H3zM10 4v16m0-9h11',
}
export function icon(name: string, size = 17) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name] || paths.dot}"/></svg>`
}
export function logo() {
  return mark.trim().replace('<svg ', '<svg width="32" height="32" aria-hidden="true" ')
}
