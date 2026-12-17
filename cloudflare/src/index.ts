/**
 * CA Ed Code worker entry point.
 *
 * Cloudflare serves the files under ./public (section JSON, table of contents, landing page)
 * directly, without running this code. The worker only sees requests that match no file:
 * the MCP endpoint at /sse, and anything unknown.
 */

import { Env, MCPRequest } from './types';
import { MCPServer } from './mcp-server';

/**
 * One structured line per request so Workers Logs can answer "who is calling
 * and for what". Invocation logs already carry headers and request.cf; this adds
 * the MCP-level fields that live in the request body.
 */
function logRequest(request: Request, ip: string, fields: Record<string, unknown>): void {
  const cf = (request.cf ?? {}) as Record<string, unknown>;
  console.log(JSON.stringify({
    evt: 'mcp_request',
    ip,
    asn: cf.asn,
    asOrg: cf.asOrganization,
    country: cf.country,
    colo: cf.colo,
    ua: request.headers.get('User-Agent'),
    referer: request.headers.get('Referer'),
    httpMethod: request.method,
    ...fields
  }));
}

export default {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);
    
    // Anything that is neither a static file nor the MCP endpoint does not exist.
    if (url.pathname !== '/sse') {
      return new Response(
        JSON.stringify({
          error: 'Not found',
          hint: 'Sections are at /edc/<section>.json, for example /edc/44000.json. See / for the full list of URLs.'
        }),
        {
          status: 404,
          headers: { 'Content-Type': 'application/json', 'Access-Control-Allow-Origin': '*' }
        }
      );
    }

    // Get client IP for rate limiting
    const ip = request.headers.get('CF-Connecting-IP') || 
                request.headers.get('X-Forwarded-For') || 
                'unknown';

    // Per-IP rate limit via the Workers Rate Limiting binding. It protects the account's
    // daily worker request allowance; the static files need none. Fails open if the binding
    // is missing.
    const limited = env.RATE_LIMITER
      ? !(await env.RATE_LIMITER.limit({ key: ip })).success
      : false;

    const headers = new Headers({
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache',
      'Connection': 'keep-alive',
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type, Accept'
    });

    if (limited) {
      logRequest(request, ip, { limited: true });
      headers.set('Retry-After', '60');
      return new Response('Rate limit exceeded', {
        status: 429,
        headers
      });
    }

    // Handle CORS preflight
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers });
    }

    // For POST requests with SSE, read the body first
    if (request.method === 'POST') {
      try {
        const body = await request.text();
        
        // Create MCP server instance
        const mcpServer = new MCPServer(env, url.origin);
        
        // Parse the request
        const mcpRequest: MCPRequest = JSON.parse(body);
        
        // Handle the request
        const response = await mcpServer.handleRequest(mcpRequest);

        logRequest(request, ip, {
          mcpMethod: mcpRequest.method,
          tool: mcpRequest.params?.name,
          section: mcpRequest.params?.arguments?.section,
          client: mcpRequest.params?.clientInfo,
          found: mcpServer.lastLookup?.found,
          versions: mcpServer.lastLookup?.versions,
          error: response.error?.code ?? (response.result?.isError ? 'tool_error' : undefined)
        });

        // Return SSE response
        return new Response(MCPServer.formatSSE(response), { headers });
        
      } catch (error) {
        console.error('Request processing error:', error);
        logRequest(request, ip, { error: 'parse_error' });
        const errorResponse = {
          jsonrpc: '2.0' as const,
          id: 'error',
          error: {
            code: -32700,
            message: 'Parse error'
          }
        };
        return new Response(MCPServer.formatSSE(errorResponse), { headers });
      }
    }

    // For GET requests or establishing SSE connection
    logRequest(request, ip, {});
    const { readable, writable } = new TransformStream();
    const writer = writable.getWriter();
    const encoder = new TextEncoder();

    // Handle the SSE connection for streaming
    ctx.waitUntil((async () => {
      try {
        // Send initial connection message
        await writer.write(encoder.encode(': ping\n\n'));

        // For GET requests, just keep the connection alive
        if (request.method === 'GET') {
          // Send periodic pings
          const interval = setInterval(async () => {
            try {
              await writer.write(encoder.encode(': ping\n\n'));
            } catch (e) {
              clearInterval(interval);
            }
          }, 30000); // Every 30 seconds

          // Keep connection open
          await new Promise(() => {}); // Never resolves
        }
      } catch (error) {
        console.error('SSE error:', error);
      } finally {
        try {
          await writer.close();
        } catch (e) {
          // Stream might already be closed
        }
      }
    })());

    return new Response(readable, { headers });
  }
};
