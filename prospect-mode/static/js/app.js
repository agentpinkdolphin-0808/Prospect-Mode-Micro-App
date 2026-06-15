let allSimilarData = [];
let allProductsData = [];
let allSimilarOpen = false;
let allProductsOpen = false;

async function analyze() {
  const name = document.getElementById('prospect-input').value.trim();
  if (!name) return;

  setLoading(true);
  clearError();
  hideResults();
  document.getElementById('status-bar').classList.add('hidden');
  document.getElementById('empty-state').classList.add('hidden');

  try {
    const res = await fetch('/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name }),
    });
    const data = await res.json();
    setLoading(false);

    if (!res.ok) {
      showError(data.message || data.error || 'An error occurred.');
      return;
    }

    allSimilarData = data.all_similar_customers || [];
    allProductsData = data.predicted_products || [];
    allSimilarOpen = false;
    allProductsOpen = false;

    renderResults(data);
  } catch (e) {
    setLoading(false);
    showError('Network error — is the server running?');
  }
}

function renderResults(d) {
  // Status bar
  const sb = document.getElementById('status-bar');
  sb.classList.remove('hidden');
  document.getElementById('status-ts').textContent = 'Researched on ' + d.timestamp;

  // Profile
  document.getElementById('p-doctors').textContent = d.profile.num_doctors;
  document.getElementById('p-locations').textContent = d.profile.num_locations;
  document.getElementById('p-specialty').textContent = d.profile.primary_specialty + '-focused';
  document.getElementById('p-asc').textContent = cap(d.profile.asc_attached);
  document.getElementById('p-subspecialties').textContent = d.profile.subspecialties;
  document.getElementById('p-procedures').textContent = d.profile.procedure_range;

  // Similar customers
  const sl = document.getElementById('similar-list');
  sl.innerHTML = '';
  (d.similar_customers || []).forEach(c => {
    sl.insertAdjacentHTML('beforeend', `
      <div class="similar-row">
        <div class="similar-thumb">🏥</div>
        <div class="similar-info">
          <div class="similar-name">${esc(c.name)}</div>
          <div class="similar-meta">${c.num_doctors} providers · ${c.num_locations} location${c.num_locations > 1 ? 's' : ''}</div>
          <div class="similar-tags">${esc(c.specialty)}-focused${c.asc_attached && c.asc_attached.toLowerCase() === 'yes' ? ' · ASC attached' : ''}</div>
        </div>
        <div style="text-align:right">
          <div class="match-badge">${c.match_pct}%</div>
          <div class="match-label">Match</div>
        </div>
      </div>`);
  });

  // Products
  const highList = document.getElementById('products-high-list');
  const medList  = document.getElementById('products-medium-list');
  highList.innerHTML = '';
  medList.innerHTML  = '';

  (d.predicted_products || []).forEach(p => {
    const pctClass = p.tier === 'High' ? 'product-pct-high' : 'product-pct-medium';
    const html = `
      <div class="product-row">
        <div class="product-icon">💊</div>
        <div class="product-info">
          <div class="product-name">${esc(p.product_name)}</div>
          <div class="product-desc">${esc(p.description)}</div>
        </div>
        <div class="${pctClass}">${p.probability}%</div>
      </div>`;
    (p.tier === 'High' ? highList : medList).insertAdjacentHTML('beforeend', html);
  });

  // Sources
  const src = document.getElementById('sources-list');
  src.innerHTML = '';
  (d.sources || []).forEach(s => {
    const valHtml = s.link
      ? `<span class="source-val clickable">${esc(s.value)}<svg class="ext-icon" viewBox="0 0 12 12" fill="none"><path d="M7 1h4v4M5 7l6-6M1 11V5h6" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`
      : `<span class="source-val">${esc(s.value)}</span>`;
    src.insertAdjacentHTML('beforeend', `
      <div class="source-row">
        <div class="source-left">
          <span class="source-check"><svg viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="6" stroke="#3ecf8e" stroke-width="1.2"/><path d="M5 8l2 2 4-4" stroke="#3ecf8e" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
          <span class="source-lbl">${esc(s.label)}</span>
        </div>
        ${valHtml}
      </div>`);
  });

  // Insights
  const ins = document.getElementById('insights-list');
  ins.innerHTML = '';
  (d.insights || []).forEach(txt => {
    ins.insertAdjacentHTML('beforeend', `
      <li class="insight-item">
        <svg viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="6" stroke="#3ecf8e" stroke-width="1.2"/><path d="M5 8l2 2 4-4" stroke="#3ecf8e" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>
        ${esc(txt)}
      </li>`);
  });
  const badge = document.getElementById('insights-api-badge');
  if (d.used_api) badge.classList.remove('hidden');
  else badge.classList.add('hidden');

  // Opportunity
  document.getElementById('opp-spend').textContent  = d.opportunity.spend_band;
  document.getElementById('opp-fit').textContent    = d.opportunity.fit;
  document.getElementById('opp-growth').textContent = d.opportunity.growth;

  // Reset expand state
  document.getElementById('all-similar-expanded').classList.add('hidden');
  document.getElementById('all-similar-expanded').innerHTML = '';
  document.getElementById('all-similar-toggle-label').textContent = 'View all similar customers';
  document.getElementById('all-products-expanded').classList.add('hidden');
  document.getElementById('all-products-expanded').innerHTML = '';
  document.getElementById('all-products-toggle-label').textContent = 'View full product list';
  document.querySelectorAll('.link-btn').forEach(b => b.classList.remove('open'));

  document.getElementById('results').classList.remove('hidden');
}

function toggleAllSimilar() {
  const el = document.getElementById('all-similar-expanded');
  const lbl = document.getElementById('all-similar-toggle-label');
  const btn = el.previousElementSibling?.previousElementSibling;

  allSimilarOpen = !allSimilarOpen;
  if (allSimilarOpen) {
    el.innerHTML = '';
    const extra = allSimilarData.slice(3);
    if (!extra.length) { allSimilarOpen = false; return; }
    extra.forEach(c => {
      el.insertAdjacentHTML('beforeend', `
        <div class="all-similar-row">
          <span>${esc(c.name)}</span>
          <span class="match-badge">${c.match_pct}%</span>
        </div>`);
    });
    el.classList.remove('hidden');
    lbl.textContent = 'Collapse';
  } else {
    el.classList.add('hidden');
    lbl.textContent = 'View all similar customers';
  }
  document.querySelectorAll('.link-btn')[0].classList.toggle('open', allSimilarOpen);
}

function toggleAllProducts() {
  const el = document.getElementById('all-products-expanded');
  const lbl = document.getElementById('all-products-toggle-label');

  allProductsOpen = !allProductsOpen;
  if (allProductsOpen) {
    el.innerHTML = '';
    allProductsData.forEach(p => {
      const pctClass = p.tier === 'High' ? 'product-pct-high' : 'product-pct-medium';
      el.insertAdjacentHTML('beforeend', `
        <div class="product-row">
          <div class="product-icon">💊</div>
          <div class="product-info">
            <div class="product-name">${esc(p.product_name)}</div>
            <div class="product-desc">${esc(p.description)}</div>
          </div>
          <div class="${pctClass}">${p.probability}%</div>
        </div>`);
    });
    el.classList.remove('hidden');
    lbl.textContent = 'Collapse';
  } else {
    el.classList.add('hidden');
    lbl.textContent = 'View full product list';
  }
  document.querySelectorAll('.link-btn')[1].classList.toggle('open', allProductsOpen);
}

function setLoading(on) {
  document.getElementById('loading-state').classList.toggle('hidden', !on);
}
function hideResults() {
  document.getElementById('results').classList.add('hidden');
}
function showError(msg) {
  document.getElementById('error-msg').textContent = msg;
  document.getElementById('error-state').classList.remove('hidden');
  document.getElementById('empty-state').classList.add('hidden');
}
function clearError() {
  document.getElementById('error-state').classList.add('hidden');
}

function cap(s) {
  if (!s) return '—';
  return s.charAt(0).toUpperCase() + s.slice(1);
}
function esc(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

// Enter key triggers analyze
document.getElementById('prospect-input').addEventListener('keydown', e => {
  if (e.key === 'Enter') analyze();
});
