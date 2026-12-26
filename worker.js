export default {
  async fetch(request, env) {
    try {
      const res = await env.ASSETS.fetch(request);
      if (res.status !== 404) return res;
    } catch (e) {}
    // SPA fallback
    return env.ASSETS.fetch(new Request(new URL('/index.html', request.url), request));
  }
};