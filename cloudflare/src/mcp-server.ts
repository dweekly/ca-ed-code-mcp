/**
 * The MCP side of the worker: one tool, fetch_ed_code, answered from the static section
 * files that corpus/build.py writes and Cloudflare serves from ./public.
 */

import { Env, MCPRequest, MCPResponse, MCPTool, SSEMessage } from './types';
import { SectionFile, formatSection, normalizeSection } from './sections';

/** Law code this worker serves, and the folder its files live in under ./public. */
const CODE_PATH = 'edc';

/** An HTTP date as ISO 8601, or null when it is missing or not a date. */
function isoTime(httpDate: string | null): string | null {
  const time = httpDate ? Date.parse(httpDate) : NaN;
  return Number.isNaN(time) ? null : new Date(time).toISOString();
}

export class MCPServer {
  /** What the last fetch_ed_code call found, for request logging. */
  lastLookup?: { found: boolean; versions?: number };

  /**
   * @param env    worker bindings; ASSETS reads the static files
   * @param origin origin of the incoming request, used to address the static files
   * @param now    clock, injectable for tests
   */
  constructor(
    private env: Env,
    private origin: string,
    private now: () => Date = () => new Date()
  ) {}

  async handleRequest(request: MCPRequest): Promise<MCPResponse> {
    try {
      switch (request.method) {
        case 'initialize':
          return this.handleInitialize(request);
        case 'tools/list':
          return this.handleToolsList(request);
        case 'tools/call':
          return await this.handleToolCall(request);
        default:
          return this.error(request.id, -32601, 'Method not found');
      }
    } catch (error) {
      console.error('MCP request error:', error);
      return this.error(request.id, -32603, 'Internal error');
    }
  }

  private handleInitialize(request: MCPRequest): MCPResponse {
    return {
      jsonrpc: '2.0',
      id: request.id,
      result: {
        protocolVersion: '0.1.0',
        capabilities: { tools: {} },
        serverInfo: { name: 'ca-ed-code-mcp', version: '0.2.0' }
      }
    };
  }

  private handleToolsList(request: MCPRequest): MCPResponse {
    const tools: MCPTool[] = [
      {
        name: 'fetch_ed_code',
        description:
          'Fetch a California Education Code section by number. Returns every version the ' +
          'Legislature publishes for that number, each with its history note and a status ' +
          'line when it is not yet in effect, not yet operative, or scheduled to end.',
        inputSchema: {
          type: 'object',
          properties: {
            section: {
              type: 'string',
              description: "The Ed Code section number (e.g., '15278', '44238.5')"
            }
          },
          required: ['section']
        }
      }
    ];
    return { jsonrpc: '2.0', id: request.id, result: { tools } };
  }

  private async handleToolCall(request: MCPRequest): Promise<MCPResponse> {
    const { name, arguments: args } = request.params || {};

    if (name !== 'fetch_ed_code') {
      return this.error(request.id, -32602, 'Unknown tool');
    }
    if (!args || args.section === undefined || args.section === null || args.section === '') {
      return this.error(request.id, -32602, 'Missing required parameter: section');
    }
    const section = normalizeSection(args.section);
    if (!section) {
      return this.error(request.id, -32602, 'Invalid section format');
    }

    const response = await this.env.ASSETS.fetch(
      new Request(new URL(`/${CODE_PATH}/${section}.json`, this.origin))
    );

    if (response.status === 404) {
      this.lastLookup = { found: false };
      return {
        jsonrpc: '2.0',
        id: request.id,
        result: {
          content: [
            {
              type: 'text',
              text:
                `Error: Could not find California Education Code section ${section}. ` +
                'Please verify the section number exists.'
            }
          ],
          isError: true
        }
      };
    }
    if (!response.ok) {
      return this.error(request.id, -32000, `Failed to read section ${section}`);
    }

    const file = (await response.json()) as SectionFile;
    this.lastLookup = { found: true, versions: file.versions.length };

    return {
      jsonrpc: '2.0',
      id: request.id,
      result: {
        content: [{ type: 'text', text: formatSection(file, this.now()) }],
        isError: false,
        // Extra fields beyond the MCP result shape, kept for callers that read them.
        section: file.section,
        title: `California ${file.code_name} section ${file.section}`,
        url: file.url,
        versions: file.versions.length,
        archiveLastModified: file.source.archive_last_modified,
        // The scraper this replaced returned the ISO time it read the Legislature's page.
        // The nearest true equivalent now is when the Legislature rebuilt the archive.
        fetchedAt: isoTime(file.source.archive_last_modified)
      }
    };
  }

  private error(id: string | number, code: number, message: string): MCPResponse {
    return { jsonrpc: '2.0', id, error: { code, message } };
  }

  /** Frame a response as one server-sent event. */
  static formatSSE(message: MCPResponse): string {
    const sseMessage: SSEMessage = { data: JSON.stringify(message) };
    let output = '';
    if (sseMessage.id) output += `id: ${sseMessage.id}\n`;
    if (sseMessage.event) output += `event: ${sseMessage.event}\n`;
    output += `data: ${sseMessage.data}\n\n`;
    return output;
  }
}
