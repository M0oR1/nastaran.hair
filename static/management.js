(() => {
  const fa = value => String(value).replace(/[0-9]/g, digit => '۰۱۲۳۴۵۶۷۸۹'[digit]);
  const latin = value => value.replace(/[۰-۹٠-٩]/g, digit => digit.charCodeAt(0) & 15);
  const two = value => String(value).padStart(2, '0');
  const today = document.body.dataset.today;

  function setupPicker() {
    const picker = document.querySelector('#date-picker');
    const days = picker.querySelector('#month-days');
    const caption = picker.querySelector('strong');
    let field;
    let year;
    let month;
    let activeRequest;

    function choose(date) {
      picker.close();
      field.value = date;
      field.dispatchEvent(new Event('input', {bubbles:true}));
      field.dispatchEvent(new Event('change', {bubbles:true}));
    }

    async function showMonth(delta = 0) {
      const serial = year * 12 + month - 1 + delta;
      year = Math.floor(serial / 12);
      month = serial % 12 + 1;
      activeRequest?.abort();
      activeRequest = new AbortController();
      days.replaceChildren();
      caption.textContent = 'در حال دریافت…';
      try {
        const query = new URLSearchParams({year, month});
        if (field.id === 'agenda-day') query.set('marks', '1');
        const res = await fetch('/admin/calendar?' + query, {signal:activeRequest.signal});
        if (!res.ok) throw new Error();
        const data = await res.json();
        caption.textContent = data.title;
        for (let i=1; i<=data.days; i++) {
          const btn = document.createElement('button');
          const date = [year,two(month),two(i)].join('/');
          btn.type = 'button';
          btn.textContent = fa(i);
          btn.dataset.date = date;
          if (i===1) btn.style.gridColumnStart = data.offset+1;
          if (date === today) btn.classList.add('today');
          if (date === latin(field.value)) btn.setAttribute('aria-current','date');
          if (data.marked.includes(i)) btn.classList.add('event');
          btn.onclick = () => choose(date);
          days.append(btn);
        }
      } catch (error) {
        if (error.name !== 'AbortError') caption.textContent = 'تقویم در دسترس نیست';
      }
    }

    window.openCalendar = input => {
      field = input;
      const parsed = latin(field.value).match(/^(\d{4})\/(\d{1,2})\//);
      const valid = parsed && +parsed[1]>=1200 && +parsed[1]<=1600 && +parsed[2]>=1 && +parsed[2]<=12;
      [year,month] = (valid ? parsed.slice(1) : today.split('/')).map(Number);
      picker.showModal();
      showMonth();
    };
    picker.querySelectorAll('[data-month]').forEach(btn => btn.onclick = () => showMonth(+btn.dataset.month));
    picker.querySelector('#go-today').onclick = () => choose(today);
    picker.querySelector('#dismiss-picker').onclick = () => picker.close();

    for (const input of document.querySelectorAll('input[data-calendar="jalali"]')) {
      const wrap = document.createElement('span');
      wrap.className = 'date-control';
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'open-calendar';
      button.setAttribute('aria-label', 'انتخاب تاریخ شمسی');
      button.innerHTML = '<i aria-hidden="true" class="bi bi-calendar3"></i>';
      input.before(wrap);
      wrap.append(input,button);
      button.onclick = () => window.openCalendar(input);
      input.dir = 'ltr';
      input.inputMode = 'numeric';
      input.oninput = () => {
        if (input.selectionStart !== input.value.length) return;
        const clean = latin(input.value).replace(/\D/g,'').slice(0,8);
        input.value = [clean.slice(0,4),clean.slice(4,6),clean.slice(6)].filter(Boolean).join('/');
      };
    }
    const jump = document.querySelector('#agenda-day');
    if (jump) {
      jump.onchange = () => jump.form.requestSubmit();
      document.querySelector('[data-choose-day]').onclick = () => window.openCalendar(jump);
    }
  }

  function setupBooking(form) {
    const fields = form.elements;
    const slotList = form.querySelector('.times');
    const save = form.querySelector('#save-appointment');
    const message = form.querySelector('#available-note');
    const earliest = form.querySelector('#next-free');
    let controller;
    let selected = slotList.dataset.original;
    const clockText = minutes => fa(two(Math.floor(minutes / 60)) + ':' + two(minutes % 60));

    async function loadTimes(firstAvailable = false) {
      controller?.abort();
      controller = new AbortController();
      save.disabled = true;
      slotList.replaceChildren();
      message.textContent = 'در حال بررسی ساعت‌های آزاد…';
      const query = new URLSearchParams({
        date: firstAvailable ? today : fields.date.value,
        duration: fields.duration.value,
        code: fields.code?.value || ''
      });
      if (firstAvailable) query.set('next', '1');
      try {
        const response = await fetch('/admin/availability?' + query, {signal:controller.signal});
        const data = await response.json();
        if (!response.ok) {
          message.textContent = data.error || 'صفحه را تازه کنید.';
          return;
        }
        if (firstAvailable) fields.date.value = data.jalali;
        message.textContent = data.date + ' · ' + data.hours;
        if (!data.slots.length) message.textContent += ' · ساعت آزاد ندارد.';
        for (const minute of data.slots) {
          const label = document.createElement('label');
          const input = document.createElement('input');
          input.type = 'radio';
          input.name = 'start';
          input.required = true;
          input.value = minute;
          input.checked = String(minute) === selected;
          const time = document.createElement('span');
          time.dir = 'ltr';
          time.textContent = clockText(minute);
          label.append(input,time);
          slotList.append(label);
        }
        save.disabled = !slotList.querySelector(':checked');
      } catch(error) {
        if (error.name !== 'AbortError') message.textContent = 'لطفاً صفحه را تازه کنید.';
      }
    }
    slotList.onchange = event => {
      selected = event.target.value;
      save.disabled = false;
    };
    earliest.onclick = () => {
      selected = '';
      loadTimes(true);
    };
    fields.service.onchange = () => {
      const option = fields.service.selectedOptions[0];
      fields.price.value = option.dataset.price;
      fields.duration.value = option.dataset.duration;
      loadTimes();
    };
    let refresh;
    for (const field of [fields.date,fields.duration]) {
      field.addEventListener('input', () => {
        controller?.abort();
        clearTimeout(refresh);
        save.disabled = true;
        slotList.replaceChildren();
        refresh = setTimeout(() => loadTimes(),300);
      });
      field.addEventListener('change', () => {
        clearTimeout(refresh);
        loadTimes();
      });
    }
    if (fields.mobile) {
      const options = [...document.querySelector('#known-numbers').options];
      const hint = document.querySelector('#client-match');
      function matchPhone() {
        const mobile = latin(fields.mobile.value).replace(/[\s()-]/g,'').replace(/^(\+98|0098)/,'0');
        const known = options.find(o => o.value === mobile);
        hint.hidden = !known;
        if (known) {
          hint.textContent = 'پرونده موجود · ' + known.text;
          fields.customer.value = known.text;
        }
      }
      fields.mobile.oninput = matchPhone;
      fields.customer.onchange = () => {
        const matches = options.filter(o => o.text === fields.customer.value);
        if (!fields.mobile.value && matches.length===1) {
          fields.mobile.value = matches[0].value;
          matchPhone();
        }
      };
      matchPhone();
    }
    loadTimes();
  }

  function setupCustomers(input) {
    const container = document.querySelector('#client-rows');
    const rows = [...container.children];
    const sorter = document.querySelector('#sort-client');
    const collator = new Intl.Collator('fa');
    input.oninput = () => {
      const query = latin(input.value).trim().toLowerCase();
      for (const row of rows) {
        row.hidden = !row.dataset.name.toLowerCase().includes(query) &&
          !row.dataset.mobile.includes(query.replace(/[\s-]/g,''));
      }
      document.querySelector('#no-clients').hidden = rows.some(row => !row.hidden);
    };
    sorter.onchange = () => {
      const key = sorter.value;
      rows.sort((a,b) => {
        if (key==='name' || key==='upcoming') return collator.compare(a.dataset[key],b.dataset[key]);
        return Number(b.dataset[key]) - Number(a.dataset[key]);
      });
      container.replaceChildren(...rows);
    };
  }

  setupPicker();
  const booking = document.querySelector('#appointment-form');
  if (booking) setupBooking(booking);
  const clients = document.querySelector('#find-client');
  if (clients) setupCustomers(clients);
  for (const button of document.querySelectorAll('[data-more]')) {
    button.onclick = () => {
      const extra = button.parentElement.querySelector('.extra-actions');
      extra.hidden = !extra.hidden;
      button.setAttribute('aria-expanded', String(!extra.hidden));
    };
  }
  for (const button of document.querySelectorAll('.visit [data-confirm]')) {
    button.onclick = () => confirm(button.dataset.confirm);
  }
  const toggle = document.querySelector('#toggle-search');
  if (toggle) toggle.onclick = () => {
    const panel = document.querySelector('#agenda-search');
    panel.hidden = !panel.hidden;
    toggle.setAttribute('aria-expanded',String(!panel.hidden));
    if (!panel.hidden) panel.elements.q.focus();
  };
  document.querySelector('#editor')?.addEventListener('invalid', event => {
    const panel = event.target.closest('details');
    if (panel) panel.open = true;
  }, true);
})();