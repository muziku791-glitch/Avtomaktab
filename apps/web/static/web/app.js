// Telefon uchun: yon menyuni ochib-yopish va jadvallarni kartochkaga aylantirish uchun ustun nomlari.
(function () {
  var body = document.body;
  var btn = document.querySelector('.menu-btn');
  var overlay = document.querySelector('.side-overlay');
  function setMenu(open) {
    body.classList.toggle('menu-open', open);
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (overlay) overlay.hidden = !open;
  }
  document.querySelectorAll('[data-menu-toggle]').forEach(function (el) {
    el.addEventListener('click', function () { setMenu(!body.classList.contains('menu-open')); });
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') setMenu(false); });

  // Qo'ng'iroqcha ro'yxati: tashqarini bosganda yopiladi.
  document.addEventListener('click', function (e) {
    document.querySelectorAll('details.bell[open]').forEach(function (d) { if (!d.contains(e.target)) d.open = false; });
  });

  // Har bir katakka ustun sarlavhasini data-label qilib yozamiz (colspan hisobga olinadi).
  document.querySelectorAll('main table').forEach(function (table) {
    if (table.classList.contains('grid-ts') || table.classList.contains('no-stack')) return;
    var head = table.querySelector('thead tr');
    if (!head) return;
    var labels = [];
    Array.prototype.forEach.call(head.cells, function (th) {
      for (var i = 0; i < (th.colSpan || 1); i++) labels.push(th.textContent.trim());
    });
    table.classList.add('stack');
    Array.prototype.forEach.call(table.tBodies, function (tb) {
      Array.prototype.forEach.call(tb.rows, function (tr) {
        var col = 0;
        Array.prototype.forEach.call(tr.cells, function (td) {
          var span = td.colSpan || 1;
          if (span === 1 && labels[col] && !td.hasAttribute('data-label')) td.setAttribute('data-label', labels[col]);
          if (span > 1) td.classList.add('span');
          if (!td.textContent.trim() && !td.querySelector('input,button,select,a,img,svg')) td.classList.add('blank');
          if (td.childNodes.length && !(td.childNodes.length === 1 && td.firstElementChild && td.firstElementChild.classList.contains('cv'))) {
            var wrap = document.createElement('div');
            wrap.className = 'cv';
            while (td.firstChild) wrap.appendChild(td.firstChild);
            td.appendChild(wrap);
          }
          col += span;
        });
      });
    });
  });
})();
