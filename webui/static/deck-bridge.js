/* HajimiDeck WebUI Bridge (injected before launcher.js)
 * Bridges window.chrome.webview to local Python HTTP RPC + SSE event stream,
 * and rewrites virtual WebView2 origins to same-origin paths.
 */
(function () {
  "use strict";

  if (window.__HAJIMI_DECK_BRIDGE__) return;
  window.__HAJIMI_DECK_BRIDGE__ = true;

  // Skip first-run tour and default to top navigation layout
  try {
    if (window.localStorage.getItem("eldennr.tour.v1") !== "1") {
      window.localStorage.setItem("eldennr.tour.v1", "1");
    }
    if (!window.localStorage.getItem("eldennr.navLayout") || !window.localStorage.getItem("eldennr.deckLayoutTopV1")) {
      window.localStorage.setItem("eldennr.navLayout", "top");
      window.localStorage.setItem("eldennr.deckLayoutTopV1", "1");
    }
  } catch (_) {}

  // Prevent Chrome translate prompt on Chinese launcher UI
  try {
    var htmlEl = document.documentElement;
    if (htmlEl) {
      htmlEl.setAttribute("lang", "zh-CN");
      htmlEl.setAttribute("translate", "no");
      htmlEl.classList.add("notranslate");
    }
    var meta = document.createElement("meta");
    meta.name = "google";
    meta.content = "notranslate";
    (document.head || document.documentElement).appendChild(meta);
  } catch (_) {}

  var listeners = new Set();
  var rpcUrl = "/__deck__/rpc";
  var eventsUrl = "/__deck__/events";

  function rewriteVirtualOrigins(value) {
    if (typeof value === "string") {
      return value
        .replace(/https:\/\/theme\.nightreign\.local\//gi, "/__theme__/")
        .replace(/https:\/\/skinshow\.nightreign\.local\//gi, "/__skinshow__/");
    }
    if (Array.isArray(value)) {
      for (var i = 0; i < value.length; i++) {
        value[i] = rewriteVirtualOrigins(value[i]);
      }
      return value;
    }
    if (value && typeof value === "object") {
      var keys = Object.keys(value);
      for (var k = 0; k < keys.length; k++) {
        value[keys[k]] = rewriteVirtualOrigins(value[keys[k]]);
      }
      return value;
    }
    return value;
  }

  function dispatchMessage(payload) {
    var safePayload = rewriteVirtualOrigins(payload);
    var evt = { data: safePayload };
    listeners.forEach(function (fn) {
      try {
        fn(evt);
      } catch (err) {
        console.error("[deck-bridge] listener error:", err);
      }
    });
  }

  function emitHostEvent(eventName, data) {
    dispatchMessage({ event: eventName, data: data || {} });
  }

  function sendRpc(msg, additionalObjects) {
    if (!msg || typeof msg !== "object") return;
    var id = msg.id || "";
    var cmd = msg.command || "";

    var bodyObj = {
      version: msg.version || 1,
      id: id,
      command: cmd,
      payload: msg.payload === undefined ? {} : msg.payload
    };

    if (additionalObjects && additionalObjects.length) {
      bodyObj.additionalObjects = Array.prototype.map.call(
        additionalObjects,
        function (f) {
          return {
            name: f && f.name ? f.name : "",
            size: f && typeof f.size === "number" ? f.size : 0,
            type: f && f.type ? f.type : ""
          };
        }
      );
    }

    fetch(rpcUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bodyObj)
    })
      .then(function (res) {
        return res.json();
      })
      .then(function (json) {
        if (!json || typeof json !== "object") {
          dispatchMessage({
            id: id,
            ok: false,
            error: { code: "BAD_RESPONSE", message: "后端返回格式无效" }
          });
          return;
        }
        if (!json.id) json.id = id;
        dispatchMessage(json);
      })
      .catch(function (err) {
        dispatchMessage({
          id: id,
          ok: false,
          error: {
            code: "BRIDGE_ERROR",
            message: (err && err.message) || "与掌机后端通信失败"
          }
        });
      });
  }

  var webviewShim = {
    postMessage: function (msg) {
      sendRpc(msg, null);
    },
    postMessageWithAdditionalObjects: function (msg, additionalObjects) {
      sendRpc(msg, additionalObjects);
    },
    addEventListener: function (type, fn) {
      if (type === "message" && typeof fn === "function") {
        listeners.add(fn);
      }
    },
    removeEventListener: function (type, fn) {
      if (type === "message" && typeof fn === "function") {
        listeners.delete(fn);
      }
    }
  };

  window.chrome = window.chrome || {};
  window.chrome.webview = webviewShim;

  // Proxy official launcher API fetches through same-origin /__deck__/proxy to bypass browser CORS
  if (typeof window.fetch === "function") {
    var origFetch = window.fetch.bind(window);
    var proxyOriginRe = /^https:\/\/(?:(?:cn\.)?hajiminr\.fun(?::(?:443|58024))?|(?:cn\.)?lobby\.hajiminr\.fun(?::443)?|dl\.hajiminr\.fun(?::443)?)\//i;
    window.fetch = function (input, init) {
      try {
        var urlStr = typeof input === "string" ? input : (input && input.url ? input.url : "");
        if (urlStr && proxyOriginRe.test(urlStr)) {
          var proxied = "/__deck__/proxy?url=" + encodeURIComponent(urlStr);
          if (typeof input === "string") {
            return origFetch(proxied, init);
          }
          var clonedInit = init ? Object.assign({}, init) : {};
          if (!clonedInit.method && input.method) clonedInit.method = input.method;
          if (!clonedInit.headers && input.headers) clonedInit.headers = input.headers;
          if (!clonedInit.signal && input.signal) clonedInit.signal = input.signal;
          var method = String(clonedInit.method || "GET").toUpperCase();
          if (clonedInit.body === undefined && method !== "GET" && method !== "HEAD" && typeof input.clone === "function") {
            return input.clone().arrayBuffer().then(function (buf) {
              if (buf && buf.byteLength > 0) {
                clonedInit.body = buf;
              }
              return origFetch(proxied, clonedInit);
            });
          }
          return origFetch(proxied, clonedInit);
        }
      } catch (_) {}
      return origFetch(input, init);
    };
  }

  // Expose helper for deck-gamepad.js & deck-keyboard.js
  window.__DECK_BRIDGE__ = {
    emitHostEvent: emitHostEvent,
    callRpc: function (command, payload) {
      var reqId =
        "deck-" +
        Date.now().toString(16) +
        "-" +
        Math.random().toString(16).slice(2, 10);
      return fetch(rpcUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          version: 1,
          id: reqId,
          command: command,
          payload: payload || {}
        })
      })
        .then(function (r) {
          if (!r.ok) {
            return {
              id: reqId,
              ok: false,
              error: { code: "HTTP_" + r.status, message: "后端请求失败 (" + r.status + ")" }
            };
          }
          return r.json();
        })
        .then(function (json) {
          if (!json || typeof json !== "object") {
            return {
              id: reqId,
              ok: false,
              error: { code: "BAD_RESPONSE", message: "后端返回格式无效" }
            };
          }
          if (!json.id) json.id = reqId;
          return rewriteVirtualOrigins(json);
        })
        .catch(function (err) {
          return {
            id: reqId,
            ok: false,
            error: {
              code: "BRIDGE_ERROR",
              message: (err && err.message) || "与掌机后端通信失败"
            }
          };
        });
    }
  };

  // Connect SSE event stream with exponential backoff reconnect
  var retryMs = 1000;
  function connectEvents() {
    if (typeof EventSource === "undefined") return;
    var es;
    try {
      es = new EventSource(eventsUrl);
    } catch (_) {
      setTimeout(connectEvents, retryMs);
      return;
    }
    es.onopen = function () {
      retryMs = 1000;
      emitHostEvent("window.stateChanged", { maximized: true });
    };
    es.onmessage = function (ev) {
      if (!ev || !ev.data) return;
      try {
        var msg = JSON.parse(ev.data);
        if (!msg || !msg.event) return;
        if (msg.event === "deck.gamepad") {
          window.dispatchEvent(
            new CustomEvent("deck-gamepad-input", { detail: msg.data || {} })
          );
          return;
        }
        dispatchMessage(msg);
      } catch (_) {}
    };
    es.onerror = function () {
      try {
        es.close();
      } catch (_) {}
      setTimeout(connectEvents, retryMs);
      retryMs = Math.min(retryMs * 2, 8000);
    };
  }

  connectEvents();
})();
