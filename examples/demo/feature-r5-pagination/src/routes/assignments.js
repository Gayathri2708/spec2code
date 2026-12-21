// HTTP routes for assignment submissions.
const { requireLearner, requireEvaluator } = require('../auth/session');
const submissionService = require('../services/submissionService');

function readJson(req) {
  return new Promise((resolve, reject) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      try { resolve(body ? JSON.parse(body) : {}); } catch (e) { reject(e); }
    });
  });
}

function send(res, status, payload) {
  res.writeHead(status, { 'Content-Type': 'application/json' });
  res.end(JSON.stringify(payload));
}

async function handle(req, res) {
  const url = new URL(req.url, 'http://localhost');

  // POST /assignments/:id/submissions  { fileName, mimeType, sizeBytes, contentBase64 }
  const submitMatch = url.pathname.match(/^\/assignments\/([\w-]+)\/submissions$/);
  if (req.method === 'POST' && submitMatch) {
    const learner = requireLearner(req);
    if (!learner) return send(res, 401, { error: 'Unauthorised' }), true;
    const body = await readJson(req);
    const submission = await submissionService.submit({
      assignmentId: submitMatch[1],
      learnerId: learner.id,
      file: body,
    });
    return send(res, 201, submission), true;
  }

  // GET /assignments/:id/submissions  (evaluators)
  if (req.method === 'GET' && submitMatch) {
    const evaluator = requireEvaluator(req);
    if (!evaluator) return send(res, 403, { error: 'Forbidden' }), true;
    const page = Math.max(1, parseInt(url.searchParams.get('page') || '1', 10) || 1);
    const items = await submissionService.listForAssignment(submitMatch[1], page);
    return send(res, 200, { items, page }), true;
  }

  return false;
}

module.exports = { handle };
