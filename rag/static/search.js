const form = document.querySelector('#search-form');
const query = document.querySelector('#query');
const collection = document.querySelector('#collection');
const role = document.querySelector('#role');
const roleScope = document.querySelector('#role-scope');
const roleUsers = document.querySelector('#role-users');
const roleUserNames = document.querySelector('#role-user-names');
const recordDate = document.querySelector('#record-date');
const advancedOptions = document.querySelector('#advanced-options');
const advancedLabel = document.querySelector('#advanced-label');
const limit = document.querySelector('#limit');
const mode = document.querySelector('#mode');
const answer = document.querySelector('#answer');
const status = document.querySelector('#status');
const outputPanel = status.closest('.output');
const answerPanel = document.querySelector('#answer-panel');
const answerTitle = document.querySelector('#answer-title');
const answerText = document.querySelector('#answer-text');
const answerPoints = document.querySelector('#answer-points');
const answerExplanation = document.querySelector('#answer-explanation');
const explanationText = document.querySelector('#explanation-text');
const matchedCollections = document.querySelector('#matched-collections');
const sampleCreation = document.querySelector('#sample-creation');
const sampleDescription = document.querySelector('#sample-description');
const createSample = document.querySelector('#create-sample');
const sourceCount = document.querySelector('#source-count');
const pinnedPanel = document.querySelector('#pinned-panel');
const pinnedSources = document.querySelector('#pinned-sources');
const matchingPanel = document.querySelector('#matching-panel');
const matchingTitle = document.querySelector('#matching-title');
const resultContext = document.querySelector('#result-context');
const resultQuery = document.querySelector('#result-query');
const recordSidebar = document.querySelector('#record-sidebar');
const graphDeliveries = document.querySelector('#graph-deliveries');
const graphDeliveryList = document.querySelector('#graph-delivery-list');
const results = document.querySelector('#results');
const suggestions = document.querySelector('#suggestions');
const trace = document.querySelector('#trace');
const submit = form.querySelector('.primary');
const reset = document.querySelector('#new-conversation');
const availableRoles = new Set(Array.from(role?.options ?? [], option => option.value));
let conversationId = null;
let suggestionTimer;
let suggestionRequest;
let overviewRequest;

for (const sample of document.querySelectorAll('.examples [data-role]')) {
  sample.hidden = !availableRoles.has(sample.dataset.role);
}

function updateRoleScope() {
  if (roleUsers) {
    const names = (role.selectedOptions[0]?.dataset.sampleUsers ?? '').split('|').filter(Boolean);
    roleUserNames.textContent = new Intl.ListFormat('en').format(names);
    roleUsers.hidden = names.length === 0;
  }
  if (!roleScope) return;
  const { collections, aggregateOnly } = role.selectedOptions[0].dataset;
  const allowed = new Set(collections.split(' ').filter(Boolean));
  for (const option of collection.options) {
    option.disabled = Boolean(option.value) && !allowed.has(option.value);
    option.hidden = option.disabled;
  }
  if (collection.selectedOptions[0]?.disabled) collection.value = '';
  updateAdvancedLabel();
  roleScope.textContent = aggregateOnly === 'true'
    ? `This role can view counts and summaries for ${allowed.size} collections.`
    : `Global search covers ${allowed.size} collections for this role.`;
}

function updateAdvancedLabel() {
  if (!advancedLabel) return;
  const count = Number(Boolean(collection.value)) + Number(Boolean(recordDate.value));
  advancedLabel.textContent = count ? `Advanced options (${count} active ${count === 1 ? 'filter' : 'filters'})` : 'Advanced options';
}

function clearConversation(message) {
  conversationId = null;
  closeSuggestions();
  clearResults();
  status.textContent = message;
  if (trace) trace.textContent = 'Submit a query to inspect the JSON.';
}

reset?.addEventListener('click', () => {
  clearConversation('New conversation ready.');
  query.focus();
});
role?.addEventListener('change', () => {
  updateRoleScope();
  clearConversation('Run a search with the selected demo role.');
});
if (role) updateRoleScope();

async function readJson(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) {
    const error = new Error(body.error || `Request failed (${response.status}).`);
    error.code = body.code;
    throw error;
  }
  return body;
}

async function search(payload, signal) {
  const receipt = await readJson('/api/input', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload), signal,
  });
  return { receipt, output: await readJson(receipt.output, { signal }) };
}

function selectedFilters() {
  const filters = {};
  if (collection?.value) filters.collections = [collection.value];
  if (recordDate?.value) filters.date = recordDate.value;
  return filters;
}

function closeSuggestions() {
  clearTimeout(suggestionTimer);
  suggestionRequest?.abort();
  suggestions.replaceChildren();
  suggestions.hidden = true;
}

query.addEventListener('input', () => {
  closeSuggestions();
  if (query.value.trim().length < 2 || submit.disabled) return;
  suggestionTimer = setTimeout(async () => {
    const controller = new AbortController();
    suggestionRequest = controller;
    try {
      const { output } = await search({
        query: query.value.trim(), role: role?.value || undefined, filters: selectedFilters(), mode: 'suggest', limit: 5,
      }, controller.signal);
      if (controller.signal.aborted) return;
      for (const record of output.results) {
        const item = document.createElement('li');
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = record.type === 'record' ? `${record.title} · ${record.collectionLabel}` : record.title;
        button.dataset.query = record.type === 'record' ? record.id : record.title;
        item.append(button);
        suggestions.append(item);
      }
      suggestions.hidden = !suggestions.childElementCount;
    } catch {
      if (!controller.signal.aborted) closeSuggestions();
    }
  }, 280);
});
suggestions.addEventListener('click', event => {
  const option = event.target.closest('button[data-query]');
  if (!option) return;
  query.value = option.dataset.query;
  query.focus();
  form.requestSubmit();
});
form.addEventListener('focusout', event => {
  if (!event.relatedTarget?.closest('.search-field')) closeSuggestions();
});
form.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !suggestions.hidden) {
    event.preventDefault();
    query.focus();
    closeSuggestions();
  } else if (event.key === 'ArrowDown' && event.target === query && !suggestions.hidden) {
    event.preventDefault();
    suggestions.querySelector('button')?.focus();
  }
});
for (const control of [collection, recordDate]) {
  control?.addEventListener('change', () => {
    closeSuggestions();
    updateAdvancedLabel();
  });
}

function clearResults() {
  overviewRequest?.abort();
  outputPanel.classList.remove('conduct-warning');
  answerTitle.textContent = 'Answer';
  answerPanel.hidden = true;
  answerPoints.replaceChildren();
  answerPoints.hidden = true;
  answerExplanation.hidden = true;
  matchedCollections.hidden = true;
  sampleCreation.hidden = true;
  createSample.onclick = null;
  sourceCount.hidden = true;
  pinnedPanel.hidden = true;
  matchingPanel.hidden = true;
  for (const panel of [resultContext, resultQuery, recordSidebar, graphDeliveries]) {
    if (panel) panel.hidden = true;
  }
  graphDeliveryList?.replaceChildren();
  pinnedSources.replaceChildren();
  results.replaceChildren();
}

async function loadOverview(path, output) {
  showResults(output);
  const controller = new AbortController();
  overviewRequest = controller;
  status.textContent = '';
  answerText.textContent = 'Preparing an answer…';
  answerPanel.hidden = false;
  let overview;
  try {
    if (new URL(path, location.href).searchParams.get('overview') === 'stream') {
      overview = await new Promise((resolve, reject) => {
        const stream = new EventSource(path);
        const complete = value => {
          stream.close();
          resolve(value);
        };
        stream.addEventListener('overview', event => {
          try {
            complete(JSON.parse(event.data));
          } catch (error) {
            stream.close();
            reject(error);
          }
        });
        stream.addEventListener('unavailable', () => complete(undefined));
        stream.onerror = () => complete(undefined);
        controller.signal.addEventListener('abort', () => complete(undefined), { once: true });
      });
    } else {
      overview = await readJson(path, { signal: controller.signal });
    }
  } catch {
    // The local summary can still answer the query when the overview request fails.
  }
  if (!controller.signal.aborted) showResults(output, overview);
}

function renderRecord(record, evidence = [], { fullDescription = false } = {}) {
  const row = document.createElement('li');
  row.id = `${fullDescription ? 'description' : 'result'}-${record.collection}:${record.id}`;
  const title = document.createElement('h4');
  if (record.url) {
    const link = document.createElement('a');
    link.href = record.url;
    link.textContent = record.title;
    title.append(link);
  } else {
    title.textContent = record.title;
  }
  const metadata = document.createElement('p');
  metadata.className = 'record-meta';
  const collectionName = record.type === 'directory' ? 'Reception directory'
    : record.collectionLabel ?? record.collection;
  const assigned = record.assignedDate ? `Assigned ${record.assignedDate}` : '';
  const registration = record.registrationPoint ? `Registration: ${record.registrationPoint}` : '';
  metadata.textContent = [record.id, collectionName, record.status, record.route, assigned, registration].filter(Boolean).join(' · ');
  row.append(title, metadata);
  if (fullDescription) {
    if (record.description) {
      const description = document.createElement('p');
      description.className = 'full-record-description';
      description.textContent = record.description;
      row.append(description);
    }
    return row;
  }
  const full = record.description || evidence[0]?.passage;
  if (full) {
    const preview = document.createElement('p');
    preview.className = 'record-preview';
    const previewLabel = /^(?:Description|Fault description|Reason|Message):\s*/i;
    const description = record.description?.split('\n').find(line => previewLabel.test(line));
    const excerpt = evidence.map(item => item.quote).join(' ') || description?.replace(previewLabel, '') || full.split('\n')[0];
    preview.textContent = excerpt.length > 220 ? `${excerpt.slice(0, 219).trimEnd()}…` : excerpt;
    const disclosure = document.createElement('details');
    const toggle = document.createElement('summary');
    const passage = document.createElement('p');
    toggle.textContent = evidence.length ? 'Full passage' : 'Record details';
    passage.textContent = full;
    disclosure.append(toggle, passage);
    row.append(preview, disclosure);
  }
  return row;
}

function showResults(output, overview) {
  const { results: initialRecords, summary, explanation, intent, answerPoints: localPoints, aggregate_only, aggregations } = output;
  const generated = overview ?? output;
  const records = [...new Map([...initialRecords, ...(overview?.matchingRecords ?? [])]
    .map(record => [`${record.collection}:${record.id}`, record])).values()];
  const related = output.related_records ?? [];
  const splitGraph = graphDeliveries && intent === 'graph' && records.length > 0 && related.length > 0;
  if (resultContext) {
    const total = output.total ?? records.length;
    const count = related.length;
    resultContext.hidden = total === 0 && output.total == null;
    resultContext.textContent = `Found ${total} matching ${total === 1 ? 'record' : 'records'}.`
      + (count ? ` Showing ${count} related ${related.every(record => record.collection === 'serviceTickets')
        ? count === 1 ? 'ticket' : 'tickets' : count === 1 ? 'record' : 'records'}.` : '');
    resultQuery.textContent = output.query ? `Query — ${output.query}` : '';
    resultQuery.hidden = !output.query;
    graphDeliveries.hidden = !splitGraph;
    graphDeliveryList.replaceChildren();
    if (splitGraph) {
      document.querySelector('#graph-deliveries-title').textContent = records.every(record => record.collection === 'materials')
        ? 'Matching deliveries' : 'Matching records';
    }
  }
  answerPoints.replaceChildren();
  pinnedSources.replaceChildren();
  results.replaceChildren();
  status.textContent = '';
  const warning = intent === 'conduct_warning';
  outputPanel.classList.toggle('conduct-warning', warning);
  const conversational = intent === 'chat' || generated.answerStatus === 'conversational';
  answerTitle.textContent = warning ? 'Warning' : conversational ? 'General answer' : 'Answer';
  explanationText.textContent = overview?.explanation ?? explanation ?? '';
  answerExplanation.hidden = !explanationText.textContent;
  if (output.sampleCreation) showSampleCreation(output);
  if (generated.answerStatus === 'insufficient_evidence' && !records.length) {
    answerText.textContent = generated.answer ?? summary;
    answerPanel.hidden = false;
    return;
  }
  const groups = output.matchedCollections ?? [];
  matchedCollections.hidden = groups.length < 2;
  if (!matchedCollections.hidden) {
    const labels = groups.map(({ label, shown }) => `${label} (${shown})`);
    matchedCollections.textContent = `Showing matches in ${new Intl.ListFormat('en').format(labels)}.`;
  }
  const evidence = generated.answerStatus === 'grounded' ? generated.evidence ?? [] : localPoints ?? [];
  const evidenceById = new Map();
  for (const item of evidence) {
    if (!evidenceById.has(item.id)) evidenceById.set(item.id, []);
    evidenceById.get(item.id).push(item);
    const point = item.quote.replace(/^(?:Description|Fault description|Reason|Message):\s*/i, '').replace(/\s+/g, ' ').trim();
    if (!point || summary.includes(point)) continue;
    const row = document.createElement('li');
    if (item.label) {
      const label = document.createElement('strong');
      label.textContent = item.label;
      row.append(label, ' — ');
    }
    row.append(/[.!?…]$/.test(point) ? point : `${point}.`);
    answerPoints.append(row);
  }
  answerText.textContent = conversational ? generated.answer ?? summary : summary;
  answerPoints.hidden = answerPoints.childElementCount === 0;
  answerPanel.hidden = false;
  if (aggregate_only) {
    for (const group of aggregations || []) {
      const row = document.createElement('li');
      row.textContent = `${group.status}: ${group.count}`;
      results.append(row);
    }
  }
  for (const record of records) {
    const cited = evidenceById.get(`${record.collection}:${record.id}`);
    if (splitGraph) graphDeliveryList.append(renderRecord(record, cited, { fullDescription: true }));
    else if (cited) pinnedSources.append(renderRecord(record, cited));
    else results.append(renderRecord(record));
  }
  if (splitGraph) {
    matchingTitle.textContent = related.every(record => record.collection === 'serviceTickets') ? 'Related tickets' : 'Related records';
    for (const record of related) results.append(renderRecord(record));
  } else {
    matchingTitle.textContent = 'Matching records';
  }
  const count = pinnedSources.childElementCount;
  sourceCount.textContent = `${count} ${count === 1 ? 'source' : 'sources'}`;
  sourceCount.hidden = count === 0;
  pinnedPanel.hidden = count === 0;
  matchingPanel.hidden = results.childElementCount === 0;
  if (recordSidebar) recordSidebar.hidden = pinnedPanel.hidden && matchingPanel.hidden;
}

function showSampleCreation({ requestId, sampleCreation: offer }) {
  sampleCreation.hidden = false;
  sampleDescription.textContent = offer.allowed
    ? offer.description
    : `${offer.description} Select Site Admin or Super Admin and run the search again to create it.`;
  createSample.hidden = !offer.allowed;
  if (!offer.allowed) return;
  createSample.onclick = async () => {
    const previousQuery = query.value;
    status.textContent = 'Creating sample data…';
    createSample.disabled = true;
    submit.disabled = true;
    if (role) role.disabled = true;
    if (reset) reset.disabled = true;
    let saved = false;
    try {
      await readJson('/api/input', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'create_demo_data', requestId }),
      });
      saved = true;
      sampleCreation.hidden = true;
      status.textContent = 'Sample data created.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      createSample.disabled = false;
      submit.disabled = false;
      if (role) role.disabled = false;
      if (reset) reset.disabled = false;
    }
    if (saved && previousQuery === query.value) form.requestSubmit();
  };
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (submit.disabled) return;
  closeSuggestions();
  clearResults();
  const answerMode = answer?.value ?? 'adaptive';
  const payload = {
    query: query.value.trim(), role: role?.value || undefined,
    answer: answerMode === 'true' ? 'deferred' : answerMode === 'false' ? false : answerMode,
  };
  if (mode) {
    Object.assign(payload, { limit: limit.valueAsNumber, mode: mode.value });
    if (mode.value === 'auto') payload.conversation_id = conversationId;
    if (mode.value === 'suggest') payload.answer = false;
    payload.filters = selectedFilters();
  }
  if (trace) trace.textContent = `POST /api/input\n${JSON.stringify(payload, null, 2)}`;
  outputPanel.hidden = false;
  status.textContent = ['adaptive', 'agentic'].includes(answerMode) ? 'Searching and checking evidence…' : 'Searching…';
  submit.disabled = true;
  if (role) role.disabled = true;
  if (reset) reset.disabled = true;
  try {
    const { receipt, output } = await search(payload);
    if (output.conversation_id) conversationId = output.conversation_id;
    if (trace) trace.textContent += `\n\n${JSON.stringify(receipt, null, 2)}\n\nGET ${receipt.output}\n${JSON.stringify(output, null, 2)}`;
    if (receipt.overview) void loadOverview(receipt.overview, output);
    else showResults(output);
  } catch (error) {
    if (error.code === 'conversation_unavailable') {
      clearConversation('Conversation expired. Run the query again to start fresh.');
    } else {
      status.textContent = error.message;
    }
  } finally {
    submit.disabled = false;
    if (role) role.disabled = false;
    if (reset) reset.disabled = false;
  }
});

mode?.addEventListener('change', () => {
  closeSuggestions();
  answer.disabled = mode.value === 'suggest';
  if (answer.disabled) answer.value = 'false';
  else answer.value = 'adaptive';
});

document.querySelector('.examples')?.addEventListener('click', event => {
  const sample = event.target.closest('button[data-query]');
  if (!sample || submit.disabled) return;
  if (sample.dataset.role && role.value !== sample.dataset.role) {
    role.value = sample.dataset.role;
    clearConversation('Run a search with the selected demo role.');
  }
  query.value = sample.dataset.query;
  collection.value = sample.dataset.collection || '';
  updateRoleScope();
  recordDate.value = sample.dataset.date || '';
  limit.value = '10';
  mode.value = sample.dataset.mode || 'auto';
  answer.disabled = mode.value === 'suggest';
  answer.value = sample.dataset.answer || (answer.disabled ? 'false' : 'adaptive');
  advancedOptions.open = Boolean(collection.value || recordDate.value || answer.value !== 'adaptive' || mode.value !== 'auto');
  updateAdvancedLabel();
  form.requestSubmit();
});
