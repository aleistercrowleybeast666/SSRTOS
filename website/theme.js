(() => {
  let theme = 'auto';
  try { theme = localStorage.getItem('ss-color') || theme; } catch {}
  const dark = matchMedia('(prefers-color-scheme: dark)');
  const apply = () => {
    document.documentElement.dataset.theme =
      theme === 'dark' || (theme !== 'light' && dark.matches) ? 'dark' : 'light';
    document.querySelector('#theme')?.setAttribute(
      'aria-pressed', String(document.documentElement.dataset.theme === 'dark'));
  };
  apply();
  dark.addEventListener('change', apply);
  document.addEventListener('DOMContentLoaded', () => {
    apply();
    document.querySelector('#theme').addEventListener('click', () => {
      theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      try { localStorage.setItem('ss-color', theme); } catch {}
      apply();
    });
  });
})();
