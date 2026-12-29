// Small helpers. Pages work without them; they only add filtering, row editing and confirmations.
(function () {
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return [].slice.call((r || document).querySelectorAll(s)); };

  // Route: filter rows by client, stage (also by clicking a station) and text.
  function filter() {
    var c = $('#rc'), s = $('#rs'), q = $('#rq');
    if (!c) return;
    var n = 0, text = q.value.toLowerCase();
    $$('.rw').forEach(function (r) {
      var show = (!c.value || r.dataset.c === c.value) && (!s.value || r.dataset.s === s.value) && r.dataset.q.indexOf(text) > -1;
      r.hidden = !show;
      if (show) n++;
    });
    $$('.st0').forEach(function (b) { b.classList.toggle('on', b.dataset.s === s.value); });
    var none = $('#none');
    if (none) none.hidden = n > 0;
  }
  document.addEventListener('input', function (e) { if (['rc', 'rs', 'rq'].indexOf(e.target.id) > -1) filter(); });
  document.addEventListener('change', function (e) { if (['rc', 'rs'].indexOf(e.target.id) > -1) filter(); });

  // Dashboard: numbers count up once; a small tooltip follows the pointer over any chart mark.
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  $$('[data-count]').forEach(function (el) {
    var end = parseFloat(el.dataset.count), suffix = el.dataset.suffix || '';
    if (reduce || !isFinite(end)) return;
    var t0 = null;
    function step(t) {
      t0 = t0 || t;
      var k = Math.min(1, (t - t0) / 900), v = end * (1 - Math.pow(1 - k, 3));
      el.textContent = Math.round(v) + suffix;
      if (k < 1) requestAnimationFrame(step);
    }
    el.textContent = '0' + suffix;
    requestAnimationFrame(step);
  });
  var tip = null;
  document.addEventListener('mousemove', function (e) {
    var m = e.target.closest && e.target.closest('[data-tip]');
    if (!m) { if (tip) tip.hidden = true; return; }
    if (!tip) { tip = document.createElement('div'); tip.className = 'vz-tip'; document.body.appendChild(tip); }
    tip.textContent = m.dataset.tip;
    tip.hidden = false;
    var x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
    tip.style.left = x + 'px';
    tip.style.top = (e.clientY + 16) + 'px';
  });

  // Grey arrow on a milestone row: show or hide its deliverable rows.
  function edRows(ms) {  // editor: the deliverable rows under a milestone row
    var out = [], r = ms.nextElementSibling;
    while (r && r.classList.contains('sub')) { out.push(r); r = r.nextElementSibling; }
    return out;
  }
  function edToggle(b, open) {
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    edRows(b.closest('tr')).forEach(function (r) { r.hidden = !open; });
  }
  document.addEventListener('click', function (e) {
    var ed = e.target.closest('[data-tg-ed]');
    if (ed) { edToggle(ed, ed.getAttribute('aria-expanded') !== 'true'); return; }
    var b = e.target.closest('[data-tg]');
    if (!b) return;
    var open = b.getAttribute('aria-expanded') !== 'true';
    b.setAttribute('aria-expanded', open ? 'true' : 'false');
    $$('[data-grp="' + b.dataset.tg + '"]').forEach(function (r) { r.hidden = !open; });
  });

  // Confirmation inside the page, in the system's own style, instead of the browser's pop-up window.
  function ask(button) {
    var d = $('#pmo-confirm');
    if (!d) {
      d = document.createElement('dialog');
      d.id = 'pmo-confirm';
      d.setAttribute('aria-labelledby', 'pmo-confirm-text');
      d.innerHTML = '<h2>Please confirm</h2><p id="pmo-confirm-text"></p>' +
        '<p class="confirm-ac"><button type="button" class="btn" data-yes>Yes, continue</button> ' +
        '<button type="button" class="btn o" data-no>Cancel</button></p>';
      document.body.appendChild(d);
      d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
    }
    $('#pmo-confirm-text', d).textContent = button.dataset.confirm;
    $('[data-yes]', d).onclick = function () {
      d.close();
      button.dataset.confirmed = '1';
      button.click();
      delete button.dataset.confirmed;
    };
    $('[data-no]', d).onclick = function () { d.close(); };
    d.showModal();
    $('[data-yes]', d).focus();
  }

  function dataRows(tbody) { return $$('tr', tbody).filter(function (tr) { return tr.querySelector('input'); }); }

  document.addEventListener('click', function (e) {
    var t = e.target.closest ? e.target : e.target.parentNode;
    var st = t.closest('.st0');
    if (st) {
      var s = $('#rs');
      s.value = s.value === st.dataset.s ? '' : st.dataset.s;
      filter();
      return;
    }
    var add = t.closest('[data-add]');
    if (add) {
      var table = add.closest('form').querySelector('[data-editor] tbody'), rows = dataRows(table), last = rows[rows.length - 1];
      if (!last) return;
      var copy = last.cloneNode(true);
      copy.classList.remove('unsure');
      $$('input', copy).forEach(function (i) { i.value = ''; });
      $$('select', copy).forEach(function (x) { x.selectedIndex = 0; });
      table.appendChild(copy);
      var first = $('input:not([type=hidden])', copy);
      if (first) first.focus();
      return;
    }
    // Operational Plan: a milestone row, and deliverable rows under it.
    var addMs = t.closest('[data-add-ms]'), addSub = t.closest('[data-add-sub]');
    if (addMs || addSub) {
      var form = (addMs || addSub).closest('form'), body = $('[data-editor] tbody', form);
      var row = $(addMs ? '#pl-ms' : '#pl-sub').content.firstElementChild.cloneNode(true);
      if (addMs) {
        body.appendChild(row);
      } else {
        var after = addSub.closest('tr'), tg = $('[data-tg-ed]', after);
        if (tg && tg.getAttribute('aria-expanded') !== 'true') edToggle(tg, true);  // open it to show the new row
        while (after.nextElementSibling && after.nextElementSibling.classList.contains('sub')) after = after.nextElementSibling;
        body.insertBefore(row, after.nextElementSibling);
      }
      $('input[name="' + (addMs ? 'r_milestone' : 'r_deliverable') + '"]', row).focus();
      return;
    }
    var del = t.closest('[data-del]');
    if (del) {
      var tb = del.closest('tbody'), tr = del.closest('tr');
      if (tr.classList.contains('ms')) {  // a milestone goes with its deliverable rows
        while (tr.nextElementSibling && tr.nextElementSibling.classList.contains('sub')) tr.nextElementSibling.remove();
        if ($$('tr.ms', tb).length === 1) {
          $$('input:not([type=hidden])', tr).forEach(function (i) { i.value = ''; });
          return;
        }
      }
      if (dataRows(tb).length > 1) {
        var next = tr.nextElementSibling;
        if (next && !next.querySelector('input')) tb.removeChild(next);
        tb.removeChild(tr);
      } else {
        $$('input', tr).forEach(function (i) { i.value = ''; });
      }
      return;
    }
    var ok = t.closest('[data-confirm]');
    if (ok && !ok.dataset.confirmed) { e.preventDefault(); ask(ok); return; }
    $$('details.pop[open]').forEach(function (d) { if (!d.contains(t)) d.open = false; });
  });

  // Award form: show the fields that belong to the chosen decision.
  document.addEventListener('change', function (e) {
    if (!e.target.matches('[data-decision]')) return;
    var f = e.target.closest('form'), yes = e.target.value === 'yes';
    var y = $('[data-yes]', f);
    if (y) y.hidden = !yes;
    $('[data-no]', f).hidden = yes;
  });

  // Review page: point at a value to see the text it came from.
  function light(k) {
    $$('.text-doc p').forEach(function (p) {
      var on = k && p.dataset.k === k;
      p.style.background = on ? '#FFC98A' : '';
      if (on) p.scrollIntoView({ block: 'nearest' });
    });
  }
  ['mouseover', 'focusin'].forEach(function (n) {
    document.addEventListener(n, function (e) {
      var v = e.target.closest && e.target.closest('.val[data-k]');
      if (v) light(v.dataset.k);
    });
  });

  // Stop double submission of the same form.
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (f.dataset.sent) { e.preventDefault(); return; }
    f.dataset.sent = '1';
    setTimeout(function () { delete f.dataset.sent; }, 4000);
  });

  // Show a part of a form only for one answer, e.g. data-when="rfb_requested=yes".
  function when() {
    $$('[data-when]').forEach(function (box) {
      var rule = box.dataset.when.split('='), form = box.closest('form');
      var on = form && form.querySelector('input[name="' + rule[0] + '"]:checked');
      box.hidden = !(on && on.value === rule[1]);
    });
  }
  document.addEventListener('change', function (e) { if (e.target.type === 'radio') when(); });
  when();
})();
