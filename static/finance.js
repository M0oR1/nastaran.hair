(() => {
  const panel = document.querySelector('.cash');
  if (!panel) return;
  const entryDialog = panel.querySelector('#cash-form');
  const entry = entryDialog.querySelector('form');
  const {kind, category, amount, booking_code: booking} = entry.elements;
  const visit = panel.querySelector('#cash-visit');
  const digits = new Intl.NumberFormat('fa-IR');
  const normalize = value => value.replace(/[۰-۹٠-٩]/g, c => String(c.charCodeAt(0) % 16));
  const options = [...category.options];
  const appointments = [...booking.options];
  const lookup = panel.querySelector('#cash-lookup');

  let manualAmount = false;
  function setAmount(value) {
    amount.value = value ? digits.format(Number(value)) : '';
  }
  amount.addEventListener('input', () => {
    manualAmount = Boolean(amount.value);
    const raw = normalize(amount.value).replace(/[٬,،\s]/g, '');
    const valid = /^\d{0,12}$/.test(raw);
    amount.setCustomValidity(valid && Number(raw) > 0 ? '' : 'مبلغ صحیح و بیشتر از صفر وارد کنید.');
    if (valid) setAmount(raw);
  });

  function previewBalance(fill) {
    const selected = booking.selectedOptions[0];
    const hint = visit.querySelector('small');
    hint.textContent = '';
    if (!selected?.value) {
      if (!manualAmount) setAmount('');
      return;
    }
    const {paid, due} = selected.dataset;
    hint.textContent = 'پرداختی ' + digits.format(paid) + ' • ماندهٔ برآوردی ' + digits.format(due) + ' تومان';
    if (fill && !manualAmount) {
      const proposed = category.value === 'refund' ? paid : due;
      setAmount(Number(proposed));
      amount.setCustomValidity('');
    }
  }

  function updateAppointments(code = '', query = '') {
    if (lookup && !query) lookup.value = '';
    const refund = category.value === 'refund';
    visit.hidden = !refund && category.value !== 'service';
    booking.disabled = visit.hidden;
    booking.required = Boolean(query);
    const filtered = appointments.filter(item => {
      if (!item.value) return true;
      if (!normalize(item.textContent).toLowerCase().includes(query)) return false;
      return refund ? Number(item.dataset.paid) > 0 : ['confirmed','done','pending'].includes(item.dataset.status);
    });
    booking.replaceChildren(...filtered);
    booking.value = filtered.some(item => item.value === code) ? code : '';
    previewBalance(Boolean(code));
  }

  function updateCategories(code = '') {
    const filtered = options.filter(option => option.dataset.kind === kind.value);
    category.replaceChildren(...filtered);
    category.value = filtered[0].value;
    if (code && kind.value === 'expense') {
      category.value = 'refund';
    }
    updateAppointments(code);
  }

  function openEntry(code) {
    entry.reset();
    manualAmount = false;
    amount.setCustomValidity('');
    const selected = appointments.find(option => option.value === code);
    kind.value = selected?.dataset.status === 'cancelled' ? 'expense' : 'income';
    updateCategories(code);
    entryDialog.showModal();
    entryDialog.scrollTop = 0;
  }
  for (const button of panel.querySelectorAll('[data-new-payment]')) {
    button.onclick = () => openEntry(button.dataset.newPayment);
  }
  for (const input of kind) {
    input.onchange = () => {
      const current = booking.selectedOptions[0];
      const refundable = Number(current?.dataset.paid) > 0;
      const linked = kind.value === 'expense' ? refundable : current?.dataset.status !== 'cancelled';
      updateCategories(linked ? booking.value : '');
    };
  }
  category.onchange = () => updateAppointments();
  if (lookup) lookup.oninput = () => {
    updateAppointments('', normalize(lookup.value).trim().toLowerCase());
    const count = booking.options.length - 1;
    visit.querySelector('small').textContent = lookup.value ? digits.format(count) + ' نوبت یافت شد' : '';
  };
  booking.onchange = () => previewBalance(true);
  if (entryDialog.dataset.selected) {
    openEntry(entryDialog.dataset.selected);
    const url = new URL(location.href);
    url.searchParams.delete('booking');
    history.replaceState(null, '', url);
  }

  for (const button of panel.querySelectorAll('[data-show]')) {
    button.onclick = () => document.getElementById(button.dataset.show).showModal();
  }
  for (const button of panel.querySelectorAll('[data-dismiss]')) {
    button.onclick = () => button.closest('dialog').close();
  }
  for (const button of panel.querySelectorAll('[data-void]')) {
    button.onclick = () => {
      const dialog = panel.querySelector('#cash-void');
      const form = dialog.querySelector('form');
      form.reset();
      form.elements.namedItem('id').value = button.dataset.void;
      dialog.querySelector('strong').textContent = button.closest('details').querySelector('summary').innerText;
      dialog.showModal();
    };
  }
  for (const button of panel.querySelectorAll('[data-group]')) {
    button.onclick = () => {
      for (const tab of panel.querySelectorAll('[data-group]')) {
        tab.setAttribute('aria-pressed', String(tab === button));
      }
      for (const section of panel.querySelectorAll('[data-breakdown]')) {
        section.hidden = section.dataset.breakdown !== button.dataset.group;
      }
    };
  }

  const search = panel.querySelector('#cash-search');
  if (!search) return;
  const entries = [...panel.querySelectorAll('.cash-entry')];
  const more = panel.querySelector('#cash-more');
  let limit = 12;
  function refreshHistory() {
    const query = normalize(search.value.trim()).toLowerCase();
    let matches = 0;
    for (const row of entries) {
      const match = normalize(row.textContent).toLowerCase().includes(query);
      if (match) matches++;
      row.hidden = !match || matches > limit;
    }
    more.hidden = matches <= limit;
    panel.querySelector('#cash-missing').hidden = matches > 0;
  }
  search.oninput = 