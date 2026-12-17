/**
 * Type definitions for the CA Ed Code worker.
 */

export interface Env {
  /** Static files under ./public: the section JSON written by corpus/build.py. */
  ASSETS: Fetcher;
  /** Workers Rate Limiting binding; optional so a config without it fails open. */
  RATE_LIMITER?: RateLimit;
}

export interface MCPRequest {
  jsonrpc: "2.0";
  id: string | number;
  method: string;
  params?: any;
}

export interface MCPResponse {
  jsonrpc: "2.0";
  id: string | number;
  result?: any;
  error?: MCPError;
}

export interface MCPError {
  code: number;
  message: string;
  data?: any;
}

export interface MCPTool {
  name: string;
  description: string;
  inputSchema: {
    type: string;
    properties: Record<string, any>;
    required?: string[];
  };
}

export interface SSEMessage {
  id?: string;
  event?: string;
  data: string;
  retry?: number;
}
