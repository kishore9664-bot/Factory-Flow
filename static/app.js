document.addEventListener('DOMContentLoaded', function () {
  // Mobile sidebar drawer
  const sidebar = document.getElementById('sidebar');
  const backdrop = document.getElementById('sidebar-backdrop');
  const toggleBtn = document.getElementById('menu-toggle');

  function closeSidebar() {
    if (sidebar) sidebar.classList.remove('open');
    if (backdrop) backdrop.classList.remove('open');
  }

  if (toggleBtn && sidebar && backdrop) {
    toggleBtn.addEventListener('click', function () {
      sidebar.classList.toggle('open');
      backdrop.classList.toggle('open');
    });
    backdrop.addEventListener('click', closeSidebar);
  }

  // Dismiss flash banners
  document.querySelectorAll('.flash-close').forEach(function (btn) {
    btn.addEventListener('click', function () {
      const box = btn.closest('.flash');
      if (box) box.remove();
    });
  });

  // Confirmation prompts for critical actions
  document.querySelectorAll('[data-confirm]').forEach(function (el) {
    el.addEventListener('click', function (e) {
      const msg = el.getAttribute('data-confirm');
      if (msg && !window.confirm(msg)) {
        e.preventDefault();
      }
    });
  });

  // Dynamic BOM scaling in Production run form
  const expectedInput = document.getElementById('prod-expected-output');
  const batchSizeEl = document.getElementById('prod-batch-size');
  const bomInputs = document.querySelectorAll('.bom-qty-input');

  if (expectedInput && batchSizeEl && bomInputs.length > 0) {
    const baseBatch = parseFloat(batchSizeEl.value || '200');
    const scaleBtn = document.getElementById('scale-bom-btn');
    function scaleBomQuantities() {
      const expected = parseFloat(expectedInput.value || '0');
      if (!expected || !baseBatch || baseBatch <= 0) return;
      const ratio = expected / baseBatch;
      bomInputs.forEach(function (inp) {
        const std = parseFloat(inp.dataset.std || '0');
        const scaled = (std * ratio).toFixed(3).replace(/\.?0+$/, '');
        inp.value = scaled;
      });
    }
    if (scaleBtn) {
      scaleBtn.addEventListener('click', scaleBomQuantities);
    }
  }

  // Auto-fill outstanding amount when selecting an invoice in Payments
  const invoiceSelect = document.getElementById('payment-invoice-select');
  const paymentAmount = document.getElementById('payment-amount-input');
  if (invoiceSelect && paymentAmount) {
    function syncBalance() {
      const opt = invoiceSelect.options[invoiceSelect.selectedIndex];
      if (opt && opt.dataset.balance) {
        paymentAmount.value = opt.dataset.balance;
        paymentAmount.max = opt.dataset.balance;
      }
    }
    invoiceSelect.addEventListener('change', syncBalance);
    if (!paymentAmount.value) syncBalance();
  }
});
