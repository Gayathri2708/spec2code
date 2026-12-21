// Session handling: reads the bearer token and refreshes it through the auth service.
const apiClient = require('../lib/apiClient');

const TOKENS = {
  'learner-token': { id: 'learner-1', role: 'learner' },
  'evaluator-token': { id: 'eval-1', role: 'evaluator' },
};

function currentUser(req) {
  const header = req.headers['authorization'] || '';
  const token = header.replace('Bearer ', '');
  return TOKENS[token] || null;
}

function requireLearner(req) {
  const user = currentUser(req);
  return user && user.role === 'learner' ? user : null;
}

function requireEvaluator(req) {
  const user = currentUser(req);
  return user && user.role === 'evaluator' ? user : null;
}

async function refreshToken(refreshTokenValue) {
  return apiClient.request('https://auth.example.com/refresh', {
    method: 'POST',
    body: { refreshToken: refreshTokenValue },
  });
}

module.exports = { currentUser, requireLearner, requireEvaluator, refreshToken };
