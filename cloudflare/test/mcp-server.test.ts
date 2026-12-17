import { describe, it, expect } from 'vitest';
import { MCPServer } from '../src/mcp-server';
import { Env } from '../src/types';

const SECTION_313 = {
  schema: 1,
  code: 'EDC',
  code_name: 'Education Code',
  section: '313',
  url: 'https://leginfo.legislature.ca.gov/faces/codes_displaySection.xhtml?lawCode=EDC&sectionNum=313.',
  versions: [
    {
      id: 'EDC313.20266192', effective_date: '2026-09-27', operative_date: null,
      inoperative_date: '2027-07-01', repeal_date: '2028-01-01', read_history: false, read_text: false,
      history: 'Amended by Stats. 2026, Ch. 619, Sec. 2.', hierarchy: ['TITLE 1. GENERAL'],
      text: 'Old rule.'
    },
    {
      id: 'EDC313.20266193', effective_date: '2026-09-27', operative_date: '2027-07-01',
      inoperative_date: null, repeal_date: null, read_history: false, read_text: false,
      history: 'Repealed (in Sec. 2) and added by Stats. 2026, Ch. 619, Sec. 3.',
      hierarchy: ['TITLE 1. GENERAL'], text: 'New rule.'
    }
  ],
  source: {
    publisher: 'California Legislative Counsel', archive_url: null,
    archive_last_modified: 'Mon, 14 Dec 2026 05:22:27 GMT', archive_etag: '"abc"'
  }
};

/** A stand-in for the static-files binding that records which paths were requested. */
function fakeEnv(files: Record<string, unknown>, status = 404) {
  const requested: string[] = [];
  const env = {
    ASSETS: {
      async fetch(request: Request): Promise<Response> {
        const path = new URL(request.url).pathname;
        requested.push(path);
        if (path in files) return new Response(JSON.stringify(files[path]), { status: 200 });
        return new Response('missing', { status });
      }
    }
  } as unknown as Env;
  return { env, requested };
}

function server(env: Env) {
  return new MCPServer(env, 'https://example.test', () => new Date('2026-12-17T20:00:00Z'));
}

function call(section: unknown) {
  return {
    jsonrpc: '2.0' as const,
    id: 1,
    method: 'tools/call',
    params: { name: 'fetch_ed_code', arguments: { section } }
  };
}

describe('fetch_ed_code', () => {
  it('reads the section file and returns every version with its status', async () => {
    const { env, requested } = fakeEnv({ '/edc/313.json': SECTION_313 });
    const mcp = server(env);
    const response = await mcp.handleRequest(call('313.'));

    expect(requested).toEqual(['/edc/313.json']);
    expect(response.result.isError).toBe(false);
    const text = response.result.content[0].text as string;
    expect(text).toContain('Old rule.');
    expect(text).toContain('New rule.');
    expect(text).toContain('NOT YET OPERATIVE: becomes operative July 1, 2027.');
    expect(response.result.section).toBe('313');
    expect(response.result.versions).toBe(2);
    expect(response.result.url).toBe(SECTION_313.url);
    expect(response.result.archiveLastModified).toBe('Mon, 14 Dec 2026 05:22:27 GMT');
    expect(response.result.fetchedAt).toBe('2026-12-14T05:22:27.000Z');
    expect(mcp.lastLookup).toEqual({ found: true, versions: 2 });
  });

  it('reports a section that does not exist as a tool error', async () => {
    const { env } = fakeEnv({});
    const mcp = server(env);
    const response = await mcp.handleRequest(call('99999'));
    expect(response.result.isError).toBe(true);
    expect(response.result.content[0].text).toContain('Could not find California Education Code section 99999');
    expect(mcp.lastLookup).toEqual({ found: false });
  });

  it('never asks the file store for a malformed section', async () => {
    const { env, requested } = fakeEnv({ '/meta.json': {} });
    for (const bad of ['../meta', 'index', '12a', '1/2']) {
      const response = await server(env).handleRequest(call(bad));
      expect(response.error?.code).toBe(-32602);
    }
    expect(requested).toEqual([]);
  });

  it('requires the section argument', async () => {
    const { env } = fakeEnv({});
    const response = await server(env).handleRequest({
      jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'fetch_ed_code', arguments: {} }
    });
    expect(response.error?.message).toBe('Missing required parameter: section');
  });

  it('returns a protocol error when the file store fails', async () => {
    const { env } = fakeEnv({}, 500);
    const response = await server(env).handleRequest(call('313'));
    expect(response.error?.code).toBe(-32000);
  });

  it('rejects other tools and methods', async () => {
    const { env } = fakeEnv({});
    const other = await server(env).handleRequest({
      jsonrpc: '2.0', id: 1, method: 'tools/call', params: { name: 'delete_everything', arguments: {} }
    });
    expect(other.error?.code).toBe(-32602);
    const unknown = await server(env).handleRequest({ jsonrpc: '2.0', id: 2, method: 'resources/list' });
    expect(unknown.error?.code).toBe(-32601);
  });
});

describe('handshake', () => {
  it('lists the one tool', async () => {
    const { env } = fakeEnv({});
    const response = await server(env).handleRequest({ jsonrpc: '2.0', id: 1, method: 'tools/list' });
    expect(response.result.tools.map((tool: { name: string }) => tool.name)).toEqual(['fetch_ed_code']);
  });

  it('frames responses as server-sent events', () => {
    expect(MCPServer.formatSSE({ jsonrpc: '2.0', id: 1, result: {} })).toBe(
      'data: {"jsonrpc":"2.0","id":1,"result":{}}\n\n'
    );
  });
});
