'use strict';
(() => {
  const en = document.documentElement.lang === 'en';
  const t = (a, b) => en ? b : a;
  const $ = s => document.querySelector(s);
  const all = s => Array.from(document.querySelectorAll(s));
  const replaceQuery = params => {
    try {
      const u = new URL(location.href);
      u.search = params.toString();
      u.hash = '';
      history.replaceState(null, '', u);
    } catch { /* Some file viewers do not allow changing the local URL. */ }
  };
  const query = new URLSearchParams(location.search);
  const set = (select, name) => {
    const target = query.get(name);
    if (Array.from(select.options).some(o => o.value === target)) select.value = target;
  };
  const selected = (els, active) => els.forEach(el => el.setAttribute('aria-pressed', String(el === active)));
  const nav = () => {
    const btn = $('#menubtn');
    const menu = $('#menu');
    function open(state) {
      menu.classList.toggle('open', state);
      btn.setAttribute('aria-expanded', String(state));
    }
    btn.addEventListener('click', () => open(!menu.classList.contains('open')));
    document.addEventListener('click', e => {
      if (!e.target.closest('.head')) open(false);
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && menu.classList.contains('open')) { open(false); btn.focus(); }
    });
    const lang = $('[data-language]');
    const dest = lang.getAttribute('href');
    const sync = () => lang.setAttribute('href', dest + location.search + location.hash);
    lang.addEventListener('click', sync);
    sync();
    all('[data-copy]').forEach(b => b.addEventListener('click', async () => {
      const code = b.closest('.code').querySelector('code');
      const label = b.querySelector('span');
      try {
        await navigator.clipboard.writeText(code.textContent);
        label.textContent = t('已复制','Copied');
      } catch {
        const selection = getSelection();
        const range = document.createRange();
        range.selectNodeContents(code);
        selection.removeAllRanges();
        selection.addRange(range);
        label.textContent = t('已选中，请复制','Selected. Copy now');
      }
      setTimeout(() => { label.textContent = t('复制','Copy'); }, 2400);
    }));
  };

  function profiles() {
    const els = all('[data-profile]');
    const link = $('.pitch .outline');
    const href = link.getAttribute('href');
    const apply = b => {
      selected(els, b);
      $('#part').textContent = b.dataset.part;
      $('#frequency').textContent = b.dataset.clock;
      $('#switch').textContent = b.dataset.value;
      link.setAttribute('href', href + '?board=' + b.dataset.profile + '&metric=switch');
    };
    els.forEach(b => b.addEventListener('click', () => apply(b)));
    apply(els[0]);
  }

  function measurements() {
    const board = $('#board'), metric = $('#metric');
    set(board, 'board');
    set(metric, 'metric');
    const units = all('[data-unit]');
    const items = all('#measure tbody tr');
    const bounds = {
      switch: t('从 Rust 上下文保存到选择下一线程，未包含整个异常入口和返回。',
        'Rust context save to selection of the next thread. Excludes parts of exception entry and return.'),
      mpu: t('非空闲应用的 MPU 更新，嵌套在切换区间内。','MPU updates for non-idle applications within the switch.'),
      wake: t('通知分派入口至下一次调度选中目标。','Notification dispatch to immediate selection of the target.'),
      restart: t('重启分派入口至下一次调度选中目标。','Restart dispatch to immediate selection of the target.'),
      budget_stop: t('耗尽预算的节拍进入 Rust 到调度器选择其他上下文。','Depleting tick entry in Rust to selection of another context.'),
      systick_phase: t('读取 SysTick 时的周期内相位，不能解释为外部中断延迟。','Within-period phase at SysTick read. Does not measure external interrupt latency.'),
      tick_body: t('节拍处理开始至写入调度请求以后。','Tick body entry to the scheduling request write.'),
    };
    let unit = query.get('unit') === 'cycles' ? 'cycles' : 'us';
    function change(initial = false) {
      const name = metric.value === 'all' ? 'switch' : metric.value;
      const fmt = v => Number(v).toLocaleString(en ? 'en-US' : 'zh-CN',
        {maximumFractionDigits: 3, minimumFractionDigits: unit === 'us' ? 3 : 0});
      const label = unit === 'us' ? 'µs' : t('周期','cycles');
      selected(units, units.find(el => el.dataset.unit === unit));
      $('#unit').textContent = label;
      let total = 0;
      const bars = [];
      const visible = el => board.value === 'all' || el.dataset.board === board.value;
      items.forEach(row => {
        row.hidden = !visible(row) || (metric.value !== 'all' && metric.value !== row.dataset.metric);
        for (const cell of row.querySelectorAll('td[data-us]')) cell.textContent = fmt(cell.dataset[unit]);
        if (row.hidden) return;
        ++total;
        if (row.dataset.metric === name) {
          bars.push({label:row.cells[1].textContent, mean:+row.cells[2].dataset[unit], max:+row.cells[5].dataset[unit]});
        }
      });
      all('.profilegrid article').forEach(el => { el.hidden = !visible(el); });
      $('#count').textContent = total + t(' 条结果', ' results');
      $('#chartTitle').textContent = Array.from(metric.options).find(o => o.value === name).text + ' · ' + label;
      $('#interval').textContent = bounds[name] || t('成功系统调用的分派区间，阻塞路径只到提交。','Successful syscall dispatch. A blocking request is measured only to submission.');
      const max = Math.max(...bars.map(b => b.max), 1);
      const root = $('#bars');
      root.replaceChildren();
      for (const b of bars) {
        const bar = document.createElement('div'), text = document.createElement('b');
        text.textContent = b.label;
        const plot = document.createElement('div');
        for (const value of [b.max, b.mean]) {
          const mark = document.createElement('i');
          mark.style.width = (100 * value / max) + '%';
          plot.append(mark);
        }
        const nums = document.createElement('code');
        nums.textContent = fmt(b.mean) + ' / ' + fmt(b.max);
        bar.append(text, plot, nums);
        root.append(bar);
      }
      if (!initial) {
        $('.metricTable').scrollTop = 0;
        replaceQuery(new URLSearchParams({board:board.value, metric:metric.value, unit}));
      }
    }
    for (const el of [board, metric]) el.addEventListener('change', () => change());
    units.forEach(b => b.addEventListener('click', () => { unit = b.dataset.unit; change(); }));
    change(true);
  }

  function verify() {
    const filters = ['group','grade','mode','mcu'].map(k => $('#' + k));
    const [group, grade, mode, mcu] = filters;
    const search = $('#search');
    const items = all('.matrix details');
    filters.forEach(s => set(s, s.id));
    search.value = (query.get('q') || '').slice(0, 90);
    const show = (initial = false) => {
      const word = search.value.trim().toLowerCase();
      let total = 0;
      for (const el of items) {
        const d = el.dataset;
        el.hidden = !el.textContent.toLowerCase().includes(word)
          || (group.value !== 'all' && group.value !== d.group)
          || (grade.value !== 'all' && grade.value !== d.grade)
          || (mcu.value !== 'all' && !d.mcu.split(' ').includes(mcu.value))
          || (mode.value !== 'all' && !d.mode.split(' ').includes(mode.value));
        if (!el.hidden) ++total;
      }
      $('#count').textContent = total;
      $('#empty').hidden = total !== 0;
      if (!initial) {
        const params = new URLSearchParams();
        if (word) params.set('q', word);
        filters.forEach(f => { if (f.value !== 'all') params.set(f.id, f.value); });
        replaceQuery(params);
      }
    };
    const reset = () => {
      search.value = '';
      filters.forEach(f => { f.value = 'all'; });
    };
    filters.forEach(s => s.addEventListener('change', () => show()));
    search.addEventListener('input', () => show());
    $('#clear').addEventListener('click', () => { reset(); show(); search.focus(); });
    const focus = () => {
      const item = items.find(el => '#' + el.id === location.hash);
      if (!item) return;
      if (item.hidden) { reset(); show(true); }
      item.open = true;
      item.scrollIntoView({block:'start'});
    };
    show(true);
    focus();
    window.addEventListener('hashchange', focus);
  }

  nav();
  const router = {home:profiles, performance:measurements, verification:verify};
  router[document.body.dataset.page]?.();
})();
