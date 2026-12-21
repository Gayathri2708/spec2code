// Append-only audit log.
const entries = [];

function log(event, details) {
  entries.push({ event, ...details });
}

function all() {
  return entries.slice();
}

module.exports = { log, all };
