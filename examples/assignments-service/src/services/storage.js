// File storage for submissions (in-memory stand-in for S3 / cloud storage).
const files = new Map();

async function saveFile({ fileName, mimeType, sizeBytes, contentBase64 }) {
  const key = `${Date.now()}-${fileName}`;
  files.set(key, { fileName, mimeType, sizeBytes, contentBase64 });
  return { key, fileName, mimeType, sizeBytes };
}

// Simulates converting the document to PDF and running a virus scan.
async function convertAndScan(stored) {
  await new Promise((resolve) => setTimeout(resolve, 50));
  return { ...stored, url: `https://files.example.com/${stored.key}` };
}

module.exports = { saveFile, convertAndScan };
