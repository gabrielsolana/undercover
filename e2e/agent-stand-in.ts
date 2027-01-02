// Stands in for the agent's service in the end-to-end tests: it keeps each request
// the backend sends it and lists them at GET /requests, so the tests can check them.
import { createServer } from "node:http";

const requests: string[] = [];

createServer((request, response) => {
  if (request.method === "GET" && request.url === "/requests") {
    response.writeHead(200, { "content-type": "application/json" });
    response.end(JSON.stringify(requests));
    return;
  }
  if (request.method === "GET" && request.url === "/health") {
    response.writeHead(200, { "content-type": "application/json" });
    response.end(JSON.stringify({ status: "ok" }));
    return;
  }
  requests.push(`${request.method ?? ""} ${request.url ?? ""}`);
  response.writeHead(202, { "content-type": "application/json" });
  response.end(JSON.stringify({ status: "accepted" }));
}).listen(Number(process.env.PORT));
