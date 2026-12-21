// Sends notifications to learners through the notification service.
const apiClient = require('../lib/apiClient');

const sent = [];

async function notifyLearner(learnerId, message) {
  sent.push({ learnerId, message });
  if (process.env.NOTIFY_URL) {
    await apiClient.request(process.env.NOTIFY_URL, { method: 'POST', body: { learnerId, message } });
  }
}

module.exports = { notifyLearner, sent };
