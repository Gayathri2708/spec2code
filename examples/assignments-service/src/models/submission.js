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

module.exports = { create, findByAssignment };
