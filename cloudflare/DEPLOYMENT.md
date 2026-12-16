# CA Ed Code MCP Server - Cloudflare Deployment

## Deployment Status ✅

The CA Ed Code MCP server has been successfully deployed to Cloudflare Workers!

### Production URL
```
https://ca-ed-code-mcp.david-5bf.workers.dev/sse
```

### Deployment Details
- **Worker Name**: ca-ed-code-mcp
- **KV Namespaces**:
  - CACHE: `add58a5e70c24941be51e8ad72fc66dc`
  - RATE_LIMIT: `1403c2115247468ca97c9fda0aaa38c0`
- **Version ID**: `bc29df2d-25d0-421b-834b-826c7eb68058`

## Testing the Deployment

### 1. Test with MCP Inspector
```bash
npx @modelcontextprotocol/inspector sse https://ca-ed-code-mcp.david-5bf.workers.dev/sse
```

### 2. Configure Claude Desktop
Add to your Claude Desktop configuration:

```json
{
  "mcpServers": {
    "ca-ed-code-remote": {
      "transport": "sse",
      "url": "https://ca-ed-code-mcp.david-5bf.workers.dev/sse"
    }
  }
}
```

### 3. Test in Claude
Ask Claude: "Can you fetch California Education Code section 15278?"

## Management Commands

### View Logs
```bash
wrangler tail ca-ed-code-mcp
```

### Update Deployment
```bash
npm run deploy
```

### Check KV Storage
```bash
# List all keys in CACHE namespace
wrangler kv key list --namespace-id=add58a5e70c24941be51e8ad72fc66dc

# Get a specific cached value
wrangler kv get "edc:15278" --namespace-id=add58a5e70c24941be51e8ad72fc66dc
```

### See Who Is Calling
Workers Logs is enabled (`[observability]` in `wrangler.toml`). Each request writes one
`mcp_request` JSON line with the caller's IP, ASN, country, user agent, MCP method, tool,
section and client name. Query it in the dashboard under the Worker's Logs tab
(filter `evt = "mcp_request"`), or watch live:
```bash
wrangler tail ca-ed-code-mcp --format=json
```

## Performance Metrics

- **Cold Start**: ~11ms
- **Response Time**: <100ms with cache hit
- **Bundle Size**: 411.84 KiB (101.06 KiB gzipped)

## Rate Limits

- **Per IP**: 60 requests/minute, enforced by the Workers Rate Limiting binding
  (`[[ratelimits]]` in `wrangler.toml`). Counters are approximate and kept per Cloudflare
  location. Over the limit returns HTTP 429 with `Retry-After: 60`.
- The limiter uses no KV. The earlier KV-based limiter spent three KV writes per tool call
  and exhausted the account's free daily KV write quota on 2026-12-15.

## Next Steps

1. Monitor usage in Cloudflare dashboard
2. Set up alerts for errors or high usage
3. Consider custom domain if needed
4. Add more California code types (Health & Safety, etc.)

## Troubleshooting

If you encounter issues:

1. Check worker logs: `wrangler tail ca-ed-code-mcp`
2. Verify KV namespaces are accessible
3. Test with curl to see raw responses
4. Check rate limit headers in responses

## Cost Monitoring

Current usage is well within free tier limits:
- Workers: 100,000 requests/day free
- KV: 100,000 reads/day, 1,000 writes/day free

Monitor usage at: https://dash.cloudflare.com/