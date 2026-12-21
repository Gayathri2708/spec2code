// Business logic for assignment submissions.
const storage = require('./storage');
const Submission = require('../models/submission');
const { notifyLearner } = require('../notifications/notify');
const audit = require('../lib/audit');

async function submit({ assignmentId, learnerId, file }) {
  // Save the uploaded file, then convert and scan it before responding.
  const stored = await storage.saveFile(file);
  const processed = await storage.convertAndScan(stored);

  const submission = Submission.create({
    assignmentId,
    learnerId,
    fileUrl: processed.url,
    status: 'submitted',
  });

  audit.log('submission.created', {
    learnerId,
    assignmentId,
    submissionId: submission.id,
    at: new Date().toISOString(),
  });

  await notifyLearner(learnerId, `Your assignment ${assignmentId} was submitted.`);
  return submission;
}

async function listForAssignment(assignmentId, page = 1) {
  // Evaluators see 20 submissions per page.
  return Submission.findPage(assignmentId, page);
}

module.exports = { submit, listForAssignment };
