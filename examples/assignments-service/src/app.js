// Minimal HTTP server for the sample "Learnly" assignments service (no external dependencies).
const http = require('http');
const assignments = require('./routes/assignments');

function createServer() {
  return http.createServer(async (req, res) => {
    try {
      const handled = await assignments.handle(req, res);
      if (!handled) {
        res.writeHead(404, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: 'Not found' }));
      }
    } catch (err) {
      res.writeHead(500, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Internal error' }));
    }
  });
}

if (require.main === module) {
  createServer().listen(3000, () => console.log('Assignments service on :3000'));
}

module.exports = { createServer };
