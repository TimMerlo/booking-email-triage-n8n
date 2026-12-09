# Generates n8n/Booking_Email_Triage_workflow.json (ASCII-only JSON, safe to copy/paste anywhere)
import json, uuid

PREPARE_EXTRACT = r'''
// Step 1: build the extraction prompt. The LLM only READS the email; all calculations happen in code.
const form = $('Booking email form').first().json;
const email = { from: form['From'] || '', subject: form['Subject'] || '', text: form['Email text'] || '' };
const prompt =
  'You extract air freight booking request details from an email.\n' +
  'Return ONLY one JSON object (no markdown, no comments). Use null for anything the email does not clearly state. Never guess.\n' +
  'Keys:\n' +
  '- origin (string as written: airport code or city), destination (same)\n' +
  '- pieces (integer, total number of packages)\n' +
  '- weight: {"value": number, "unit": "kg" or "lb"} total gross weight of the whole shipment\n' +
  '- dimensions: array of {"length": number, "width": number, "height": number, "unit": "cm" or "in" or "m", "pieces": integer} one entry per package size\n' +
  '- commodity (string)\n' +
  '- dangerous_goods: "yes" or "no" or null (null if the email does not say)\n' +
  '- ready_date: "YYYY-MM-DD" only if a full date is written, else null\n' +
  '- incoterm (string or null)\n' +
  'Do not convert units and do not calculate anything.\n\n' +
  'EMAIL SUBJECT: ' + email.subject + '\nEMAIL TEXT:\n' + email.text;
return [{ json: { email, llm_body: { model: 'claude-haiku-5-5', max_tokens: 3000, messages: [{ role: 'user', content: prompt }] } } }];
'''

VALIDATE = r'''
// Step 2: parse the LLM answer, convert units, calculate chargeable weight, find what is missing.
const email = $('Prepare extraction').first().json.email;
const resp = $input.first().json;
const text = ((resp.content || []).find(b => b.type === 'text') || {}).text || '';
let data = null, parse_error = '';
try {
  const m = text.match(/\{[\s\S]*\}/);            // tolerate ```json fences or a sentence around the JSON
  data = JSON.parse(m ? m[0] : text);
} catch (e) { parse_error = 'Could not read the extraction result.'; }

const num = v => (typeof v === 'number' && isFinite(v) && v > 0) ? v : null;
const out = { email, extracted: data, flags: [], missing_fields: [], status: 'extraction_failed' };
if (data) {
  const w = data.weight || {};
  const wv = num(w.value);
  const gross = wv === null ? null : +(String(w.unit).toLowerCase().startsWith('lb') ? wv * 0.45359237 : wv).toFixed(1);
  const toCm = { cm: 1, in: 2.54, m: 100 };
  const lines = Array.isArray(data.dimensions) ? data.dimensions : [];
  const pieces = Number.isInteger(data.pieces) && data.pieces > 0 ? data.pieces : null;
  let volCm3 = 0, dimsOk = lines.length > 0;
  for (const d of lines) {
    const f = toCm[String(d.unit || 'cm').toLowerCase()];
    const L = num(d.length), W = num(d.width), H = num(d.height);
    if (!f || !L || !W || !H) { dimsOk = false; continue; }
    const n = Number.isInteger(d.pieces) && d.pieces > 0 ? d.pieces : (lines.length === 1 && pieces ? pieces : 1);
    volCm3 += (L * f) * (W * f) * (H * f) * n;
  }
  const volumetric = dimsOk ? +(volCm3 / 6000).toFixed(1) : null;          // IATA standard 6000 cm3 per kg
  const chargeable = (gross !== null && volumetric !== null) ? Math.ceil(Math.max(gross, volumetric) * 2) / 2 : null;   // rounded up to 0.5 kg
  const dg = ['yes', 'no'].includes(String(data.dangerous_goods).toLowerCase()) ? String(data.dangerous_goods).toLowerCase() : null;
  const ready = /^\d{4}-\d{2}-\d{2}$/.test(String(data.ready_date || '')) ? data.ready_date : null;
  Object.assign(out, {
    origin: data.origin || null, destination: data.destination || null, pieces, commodity: data.commodity || null,
    incoterm: data.incoterm || null, dangerous_goods: dg, ready_date: ready,
    gross_weight_kg: gross, volumetric_weight_kg: volumetric, chargeable_weight_kg: chargeable,
  });
  const req = { origin: out.origin, destination: out.destination, pieces, weight: gross, dimensions: dimsOk ? true : null,
                commodity: out.commodity, dangerous_goods: dg, ready_date: ready };
  out.missing_fields = Object.keys(req).filter(k => req[k] === null || req[k] === undefined || req[k] === '');
  out.status = out.missing_fields.length ? 'missing_info' : 'complete';
  if (dg === 'yes') out.flags.push('Dangerous goods: needs DG review before quoting');
  if (chargeable !== null && gross !== null && volumetric > gross) out.flags.push('Volumetric weight is higher than gross weight');
} else {
  out.missing_fields = ['origin', 'destination', 'pieces', 'weight', 'dimensions', 'commodity', 'dangerous_goods', 'ready_date'];
  out.flags.push(parse_error);
}
return [{ json: out }];
'''

PREPARE_DRAFT = r'''
// Step 3: ask for a short DRAFT reply. It is never sent automatically.
const d = $input.first().json;
const names = { origin: 'origin', destination: 'destination', pieces: 'number of pieces', weight: 'total weight', dimensions: 'dimensions of each piece',
                commodity: 'description of the goods', dangerous_goods: 'whether the goods are dangerous goods (yes/no)', ready_date: 'cargo ready date' };
let task;
if (d.status === 'complete') {
  task = 'Write a short, polite reply that confirms the details we received (route, pieces, weight, goods, ready date) and says a quote will follow. Do NOT mention any price or rate.' +
         (d.dangerous_goods === 'yes' ? ' The goods are dangerous goods: also ask for the shipper\'s dangerous goods declaration, the UN number and the safety data sheet.' : '');
} else {
  task = 'Write a short, polite reply that asks ONLY for these missing items: ' + d.missing_fields.map(k => names[k] || k).join(', ') + '. Do not ask for anything else and do not mention any price.';
}
const prompt = 'You write replies for a freight forwarder\'s booking desk. ' + task + ' Maximum 90 words, plain text, no subject line, sign as "Booking desk".\n\n' +
  'Sender: ' + d.email.from + '\nOriginal subject: ' + d.email.subject + '\nOriginal email:\n' + d.email.text;
return [{ json: { ...d, llm_body: { model: 'claude-haiku-5-5', max_tokens: 3000, messages: [{ role: 'user', content: prompt }] } } }];
'''

COMPOSE = r'''
// Step 4: build the database record and the Telegram message. If the LLM draft failed, use a template (never empty).
const d = $('Prepare draft').first().json;
const resp = $input.first().json;
const nice = { origin: 'origin', destination: 'destination', pieces: 'number of pieces', weight: 'total weight', dimensions: 'dimensions',
               commodity: 'goods description', dangerous_goods: 'dangerous goods yes/no', ready_date: 'ready date' };
const missingText = d.missing_fields.map(k => nice[k] || k).join(', ');
const block = (resp.content || []).find(b => b.type === 'text');
const truncated = resp.stop_reason === 'max_tokens';
let draft = (!truncated && block && block.text || '').trim();
const llm = !!draft;
if (!draft) draft = d.status === 'complete'
  ? 'Thank you for your request. We have received the details and will send you a quote shortly.\nBooking desk'
  : 'Thank you for your request. To prepare a quote we still need: ' + missingText + '.\nBooking desk';

const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const kg = v => v === null || v === undefined ? '-' : v + ' kg';
const lines = [
  `<b>Booking request: ${d.status === 'complete' ? 'complete' : d.status === 'missing_info' ? 'information missing' : 'could not be read'}</b>`,
  `From: ${esc(d.email.from)}`, `Subject: ${esc(d.email.subject)}`, '',
  `Route: ${esc(d.origin || '?')} - ${esc(d.destination || '?')}`,
  `Pieces: ${d.pieces ?? '?'}   Goods: ${esc(d.commodity || '?')}`,
  `DG: ${d.dangerous_goods || '?'}   Ready: ${d.ready_date || '?'}   Incoterm: ${esc(d.incoterm || '-')}`,
  `Gross ${kg(d.gross_weight_kg)} | volumetric ${kg(d.volumetric_weight_kg)} | <b>chargeable ${kg(d.chargeable_weight_kg)}</b>`,
];
if (d.missing_fields.length) lines.push(`Missing: ${esc(missingText)}`);
for (const f of d.flags) lines.push(`Flag: ${esc(f)}`);
lines.push('', '<b>Draft reply (not sent):</b>', esc(draft.slice(0, 1500)), '', llm ? 'Draft written by Claude. Review before sending.' : 'Draft from template (LLM unavailable). Review before sending.');

const record = {
  sender: d.email.from, subject: d.email.subject, raw_email: d.email.text, origin: d.origin ?? null, destination: d.destination ?? null,
  pieces: d.pieces ?? null, gross_weight_kg: d.gross_weight_kg ?? null, volumetric_weight_kg: d.volumetric_weight_kg ?? null,
  chargeable_weight_kg: d.chargeable_weight_kg ?? null, commodity: d.commodity ?? null, dangerous_goods: d.dangerous_goods ?? null,
  ready_date: d.ready_date ?? null, incoterm: d.incoterm ?? null, status: d.status, missing_fields: d.missing_fields, flags: d.flags,
  draft_reply: draft, extracted: d.extracted ?? null,
};
return [{ json: { record, telegram_text: lines.join('\n'), completion_text: `Status: ${d.status}. A draft reply was sent to the booking desk chat for review.` } }];
'''

def nid(): return str(uuid.uuid4())
def http(name, pos, url, cred, **extra):
    p = {'method': 'GET', 'url': url, 'authentication': 'predefinedCredentialType', 'nodeCredentialType': cred, 'options': {}}
    p.update(extra)
    return {'parameters': p, 'id': nid(), 'name': name, 'type': 'n8n-nodes-base.httpRequest', 'typeVersion': 4.2, 'position': pos}
def claude(name, pos):
    return http(name, pos, 'https://api.anthropic.com/v1/messages', 'anthropicApi', method='POST', sendHeaders=True,
                headerParameters={'parameters': [{'name': 'anthropic-version', 'value': '2023-06-01'}]},
                sendBody=True, specifyBody='json', jsonBody='={{ JSON.stringify($json.llm_body) }}')
def code(name, pos, js): return {'parameters': {'jsCode': js.strip()}, 'id': nid(), 'name': name, 'type': 'n8n-nodes-base.code', 'typeVersion': 2, 'position': pos}

nodes = [
 {'parameters': {'formTitle': 'Booking request triage', 'formDescription': 'Paste a customer email. The workflow extracts the shipment details, calculates the chargeable weight and prepares a draft reply for review.',
   'formFields': {'values': [
     {'fieldLabel': 'From', 'fieldType': 'text', 'requiredField': True},
     {'fieldLabel': 'Subject', 'fieldType': 'text', 'requiredField': False},
     {'fieldLabel': 'Email text', 'fieldType': 'textarea', 'requiredField': True}]},
   'options': {'path': 'booking', 'appendAttribution': False}},
  'id': nid(), 'name': 'Booking email form', 'type': 'n8n-nodes-base.formTrigger', 'typeVersion': 2.3, 'position': [0, 0]},
 {'parameters': {'assignments': {'assignments': [
     {'id': nid(), 'name': 'supabase_url', 'value': 'https://YOUR-PROJECT-REF.supabase.co', 'type': 'string'},
     {'id': nid(), 'name': 'telegram_chat_id', 'value': 'YOUR_TELEGRAM_CHAT_ID', 'type': 'string'}]}, 'options': {}},
  'id': nid(), 'name': 'Config (edit me)', 'type': 'n8n-nodes-base.set', 'typeVersion': 3.4, 'position': [240, 0]},
 code('Prepare extraction', [480, 0], PREPARE_EXTRACT),
 claude('Ask Claude (extract)', [720, 0]),
 code('Validate and calculate', [960, 0], VALIDATE),
 code('Prepare draft', [1200, 0], PREPARE_DRAFT),
 claude('Ask Claude (draft reply)', [1440, 0]),
 code('Compose record', [1680, 0], COMPOSE),
 http('Save to Supabase', [1920, -100], "={{ $('Config (edit me)').first().json.supabase_url }}/rest/v1/booking_requests", 'supabaseApi', method='POST',
      sendHeaders=True, headerParameters={'parameters': [{'name': 'Prefer', 'value': 'return=minimal'}]},
      sendBody=True, specifyBody='json', jsonBody="={{ JSON.stringify($('Compose record').first().json.record) }}"),
 {'parameters': {'resource': 'message', 'operation': 'sendMessage', 'chatId': "={{ $('Config (edit me)').first().json.telegram_chat_id }}",
                 'text': "={{ $('Compose record').first().json.telegram_text }}", 'additionalFields': {'parse_mode': 'HTML', 'appendAttribution': False}},
  'id': nid(), 'name': 'Send to booking desk (Telegram)', 'type': 'n8n-nodes-base.telegram', 'typeVersion': 1.2, 'position': [2160, -100]},
 {'parameters': {'operation': 'completion', 'respondWith': 'text', 'completionTitle': 'Request processed',
                 'completionMessage': "={{ $('Compose record').first().json.completion_text }}", 'options': {}},
  'id': nid(), 'name': 'Form completion', 'type': 'n8n-nodes-base.form', 'typeVersion': 2.3, 'position': [2400, -100]},
]
by = {n['name']: n for n in nodes}
for n in ('Ask Claude (extract)', 'Ask Claude (draft reply)'):
    by[n]['onError'] = 'continueRegularOutput'          # LLM down -> the report still goes out (status extraction_failed / template draft)
    by[n]['retryOnFail'] = True; by[n]['maxTries'] = 3; by[n]['waitBetweenTries'] = 3000
by['Save to Supabase']['onError'] = 'continueRegularOutput'   # a database hiccup must not hide the Telegram message
by['Save to Supabase']['retryOnFail'] = True; by['Save to Supabase']['maxTries'] = 3; by['Save to Supabase']['waitBetweenTries'] = 3000
by['Send to booking desk (Telegram)']['retryOnFail'] = True; by['Send to booking desk (Telegram)']['maxTries'] = 3; by['Send to booking desk (Telegram)']['waitBetweenTries'] = 3000

order = ['Booking email form', 'Config (edit me)', 'Prepare extraction', 'Ask Claude (extract)', 'Validate and calculate', 'Prepare draft',
         'Ask Claude (draft reply)', 'Compose record', 'Save to Supabase', 'Send to booking desk (Telegram)', 'Form completion']
conn = {a: {'main': [[{'node': b, 'type': 'main', 'index': 0}]]} for a, b in zip(order, order[1:])}
wf = {'name': 'Booking Email Triage', 'id': 'BookingTriage0001', 'nodes': nodes, 'connections': conn, 'settings': {'executionOrder': 'v1'}, 'active': False}
open('n8n/Booking_Email_Triage_workflow.json', 'w').write(json.dumps(wf, indent=2, ensure_ascii=True))
print('written', len(nodes), 'nodes')
