const form = document.querySelector('#search-form');
const query = document.querySelector('#query');
const collection = document.querySelector('#collection');
const role = document.querySelector('#role');
const roleScope = document.querySelector('#role-scope');
const recordDate = document.querySelector('#record-date');
const limit = document.querySelector('#limit');
const mode = document.querySelector('#mode');
const answer = document.querySelector('#answer');
const status = document.querySelector('#status');
const results = document.querySelector('#results');
const generated = document.querySelector('#generated');
const trace = document.querySelector('#trace');
const submit = form.querySelector('.primary');

function updateRoleScope() {
  const allowed = new Set(role.selectedOptions[0].dataset.collections.split(' '));
  for (const option of collection.options) {
    option.disabled = Boolean(option.value) && !allowed.has(option.value);
    option.hidden = option.disabled;
  }
  if (collection.selectedOptions[0]?.disabled) collection.value = '';
  roleScope.textContent = `This demo role can search ${allowed.size} collections. The date filter matches the record’s registered date.`;
}

role.addEventListener('change', () => {
  updateRoleScope();
  results.replaceChildren();
  generated.hidden = true;
  status.textContent = 'Run a search with the selected demo role.';
  trace.textContent = 'Submit a query to inspect the JSON.';
});
updateRoleScope();

async function readJson(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status}).`);
  return body;
}

function showResults(output) {
  const { results: records, total, answer: answerText, answerError, sources } = output;
  status.textContent = Number.isInteger(total)
    ? `${total} ${total === 1 ? 'match' : 'matches'} · ${records.length} shown`
    : `${records.length} ${records.length === 1 ? 'result' : 'results'}`;
  if (!records.length && !total) status.textContent = 'No matching records in the demo scope.';
  if (answerText) {
    generated.hidden = false;
    generated.textContent = sources?.length ? `${answerText} Sources: ${sources.join(', ')}` : answerText;
  } else if (answerError) {
    generated.hidden = false;
    generated.textContent = `Answer unavailable. ${answerError}`;
  }
  for (const record of records) {
    const row = document.createElement('li');
    const title = document.createElement('h3');
    const metadata = document.createElement('p');
    title.textContent = record.title;
    metadata.className = 'meta';
    metadata.textContent = [record.id, record.collection, record.status, record.route].filter(Boolean).join(' · ');
    row.append(title, metadata);
    if (record.description) {
      const description = document.createElement('p');
      description.textContent = record.description;
      row.append(description);
    }
    results.append(row);
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (submit.disabled) return;
  const payload = { query: query.value.trim(), role: role.value, limit: limit.valueAsNumber, mode: mode.value, answer: answer.value === 'true' };
  if (collection.value || recordDate.value) payload.filters = {};
  if (collection.value) payload.filters.collections = [collection.value];
  if (recordDate.value) payload.filters.date = recordDate.value;
  const request = `POST /api/input\n${JSON.stringify(payload, null, 2)}`;
  trace.textContent = request;
  status.textContent = 'Searching…';
  submit.disabled = true;
  role.disabled = true;
  results.replaceChildren();
  generated.hidden = true;
  try {
    const receipt = await readJson('/api/input', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
    });
    const outputPath = `/api/output?id=${encodeURIComponent(receipt.requestId)}`;
    const output = await readJson(outputPath);
    showResults(output);
    trace.textContent = `${request}\n\n${JSON.stringify(receipt, null, 2)}\n\nGET ${outputPath}\n${JSON.stringify(output, null, 2)}`;
  } catch (error) {
    status.textContent = error.message;
  } finally {
    submit.disabled = false;
    role.disabled = false;
  }
});

mode.addEventListener('change', () => {
  answer.disabled = mode.value === 'suggest';
  if (answer.disabled) answer.value = 'false';
});

document.querySelector('.examples').addEventListener('click', event => {
  const sample = event.target.closest('button[data-query]');
  if (!sample || submit.disabled) return;
  if (sample.dataset.role) role.value = sample.dataset.role;
  query.value = sample.dataset.query;
  collection.value = sample.dataset.collection || '';
  updateRoleScope();
  recordDate.value = sample.dataset.date || '';
  limit.value = '10';
  mode.value = sample.dataset.mode || 'auto';
  answer.disabled = mode.value === 'suggest';
  answer.value = sample.dataset.answer || 'false';
  form.requestSubmit();
});
