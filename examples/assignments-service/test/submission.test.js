const test = require('node:test');
const assert = require('node:assert');
const submissionService = require('../src/services/submissionService');
const audit = require('../src/lib/audit');
const { sent } = require('../src/notifications/notify');

test('a submission is stored, audited and the learner is notified', async () => {
  const submission = await submissionService.submit({
    assignmentId: 'a1',
    learnerId: 'learner-1',
    file: { fileName: 'essay.pdf', mimeType: 'application/pdf', sizeBytes: 1000, contentBase64: 'AA==' },
  });
  assert.equal(submission.status, 'submitted');
  assert.ok(audit.all().some((e) => e.submissionId === submission.id));
  assert.ok(sent.some((n) => n.learnerId === 'learner-1'));
});
