// In-memory submission store (stand-in for MongoDB).
const { randomUUID } = require('crypto');

const submissions = [];

function create(fields) {
  const submission = { id: randomUUID(), createdAt: new Date().toISOString(), ...fields };
  submissions.push(submission);
  return submission;
}

function findByAssignment(assignmentId) {
  return submissions.filter((s) => s.assignmentId === assignmentId);
}

// One page of submissions for an assignment, oldest first.
function findPage(assignmentId, page = 1, pageSize = 20) {
  const start = (page - 1) * pageSize;
  return findByAssignment(assignmentId).slice(start, start + pageSize);
}

module.exports = { create, findByAssignment, findPage };
