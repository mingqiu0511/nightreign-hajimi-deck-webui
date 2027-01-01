/* HajimiDeck Pure Steam Deck Gamepad Navigation Engine
 * Full controller-first interaction for the original Windows launcher UI:
 * - Always-on gamepad focus (auto-focuses on load, page switch, modal open/close)
 * - Strictly single-source input (evdev SSE disables browser Gamepad API polling to prevent double-input)
 * - 2D spatial navigation with scroll-edge continuation & sidebar<->content seamless crossing
 * - Native support for sliders (Left/Right adjust), toggles, selects, tabs, cards, modals, drawers
 * - LB/RB: top-level pages | LT/RT: sub-tabs or page scroll | R-stick: smooth scroll
 * - A: confirm / toggle / open virtual keyboard | B: close keyboard/menu/modal -> Home -> Exit prompt
 * - X: page primary shortcut | Y: refresh | Select: jump to top bar (account/friends/inbox)
 * - Start: Steam Deck Quick Menu (Home / Friends / Inbox / Refresh / Exit Launcher)
 */
(function () {
  "use strict";

  if (window.__DECK_GAMEPAD__) return;

  var FOCUSABLE_SELECTOR = [
    "button:not([disabled]):not([aria-hidden='true'])",
    "a[href]:not([aria-hidden='true'])",
    "input:not([disabled]):not([type='hidden'])",
    "label:has(> input[type='checkbox']:not([disabled]))",
    "label:has(> input[type='radio']:not([disabled]))",
    "select:not([disabled])",
    "textarea:not([disabled])",
    "[role='button']:not([aria-disabled='true'])",
    "[role='tab']:not([aria-disabled='true'])",
    "[role='switch']:not([aria-disabled='true'])",
    "[role='checkbox']:not([aria-disabled='true'])",
    "[role='radio']:not([aria-disabled='true'])",
    "[tabindex]:not([tabindex='-1'])",
    ".gcard",
    ".skin-card",
    ".room-card",
    ".record-item",
    ".mod-item",
    ".deck-qm-btn"
  ].join(",");

  var NAV_SELECTOR = [
    '[data-tour="nav-home"]',
    '[data-tour="nav-mods"]',
    '[data-tour="nav-skins"]',
    '[data-tour="nav-network"]',
    '[data-tour="nav-records"]',
    '[data-tour="nav-community"]',
    '[data-tour="nav-news"]',
    '[data-tour="nav-wiki"]',
    '[data-tour="nav-sponsor"]',
    '[data-tour="nav-logs"]',
    '[data-tour="nav-settings"]',
    '[data-tour="nav-updates"]'
  ].join(",");

  var MODAL_SELECTORS = [
    "#deck-diag-backdrop.open",
    "#deck-update-backdrop.open",
    "#deck-select-backdrop.open",
    "#deck-quick-menu-backdrop.open",
    "[role='menu']",
    "[aria-modal='true']",
    ".dialog-backdrop",
    ".modal-backdrop",
    ".friends-drawer.open",
    ".messages-drawer.open",
    ".friends-drawer",
    ".messages-drawer",
    ".layout-chooser",
    ".tour",
    "[role='dialog']"
  ];

  var currentFocus = null;
  var currentAncestor = null;
  var hintBar = null;
  var quickMenuBackdrop = null;
  var selectBackdrop = null;
  var selectTarget = null;
  var updateBackdrop = null;
  var diagBackdrop = null;
  var updateInfo = null;
  var updatePollTimer = null;
  var updateBusy = false;
  var topBarFocused = false;
  var activeRoomCard = null;
  var gamepadMode = true;
  var backendGamepadActive = false;
  var lastDispatch = { cmd: "", at: 0 };
  var lastHintKey = "";
  var rafId = 0;
  var REPEAT_INITIAL = 310;
  var REPEAT_INTERVAL = 110;
  var pollState = {};
  var autoFocusTimer = null;

  function isVisible(el) {
    if (!el || !el.isConnected) return false;
    if (el.disabled || el.getAttribute("aria-disabled") === "true") return false;
    if (el.closest("#deck-vkbd-backdrop, #deck-hint-bar")) return false;
    var style = window.getComputedStyle(el);
    if (!style || style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity) === 0) {
      return false;
    }
    var rect = el.getBoundingClientRect();
    return rect.width >= 6 && rect.height >= 6;
  }

  function getActiveScope() {
    for (var i = 0; i < MODAL_SELECTORS.length; i++) {
      var list = document.querySelectorAll(MODAL_SELECTORS[i]);
      for (var j = list.length - 1; j >= 0; j--) {
        if (isVisible(list[j])) return list[j];
      }
    }
    return document.getElementById("root") || document.body;
  }

  function isModalScope(scope) {
    return scope && scope !== document.getElementById("root") && scope !== document.body;
  }

  function clearActiveRoomCard() {
    if (activeRoomCard && activeRoomCard.classList) {
      activeRoomCard.classList.remove("deck-room-entered");
    }
    activeRoomCard = null;
  }

  function getFocusables(scope) {
    var root = scope || getActiveScope();
    var inModal = isModalScope(root);
    if (activeRoomCard && (!isVisible(activeRoomCard) || inModal)) {
      clearActiveRoomCard();
    }
    // Layer 2: inside an entered .room-card, only focus controls inside that card
    if (!inModal && !topBarFocused && activeRoomCard) {
      var innerRaw = activeRoomCard.querySelectorAll(FOCUSABLE_SELECTOR);
      var innerRes = [];
      for (var k = 0; k < innerRaw.length; k++) {
        var iel = innerRaw[k];
        if (iel === activeRoomCard || !isVisible(iel)) continue;
        innerRes.push(iel);
      }
      if (innerRes.length) return innerRes;
      clearActiveRoomCard();
    }
    // When focused on top bar, restrict focusables strictly to visible top-bar controls (account avatar, friends, inbox)
    if (!inModal && topBarFocused) {
      var topRaw = document.querySelectorAll(
        ".topbar .top-right button, .topbar .account-chip, .account-chip, .topbar [aria-label*='好友'], .topbar [aria-label*='消息'], .topbar [aria-label*='Friend' i], .topbar [aria-label*='Message' i]"
      );
      var topRes = [];
      for (var ti = 0; ti < topRaw.length; ti++) {
        var tel = topRaw[ti];
        if (isVisible(tel) && topRes.indexOf(tel) === -1) {
          topRes.push(tel);
        }
      }
      if (topRes.length) return topRes;
      topBarFocused = false;
    }
    // By default, keep gamepad selection inside the active .page content (use LB/RB for top nav)
    var searchRoot = root;
    if (!inModal && !topBarFocused) {
      var pageEl = document.querySelector(".page");
      if (pageEl && isVisible(pageEl)) {
        searchRoot = pageEl;
      }
    }
    var raw = searchRoot.querySelectorAll(FOCUSABLE_SELECTOR);
    var result = [];
    for (var i = 0; i < raw.length; i++) {
      var el = raw[i];
      if (!isVisible(el)) continue;
      if (!inModal && !topBarFocused && el.closest(".topbar, .sidebar, nav, .side-nav, .top-nav")) {
        continue;
      }
      // Layer 1 on network/skins pages: focus .room-card / .skin-card as a whole, skip inner buttons until A is pressed
      if (!inModal && !topBarFocused && !activeRoomCard) {
        var parentCard = el.closest(".room-card, .skin-card");
        if (parentCard && parentCard !== el) {
          continue;
        }
      }
      if (el.tagName === "INPUT" && (el.type === "checkbox" || el.type === "radio")) {
        if (el.parentElement && el.parentElement.tagName === "LABEL") continue;
        var r = el.getBoundingClientRect();
        if (r.width < 4 || r.height < 4) continue;
      }
      result.push(el);
    }
    return result;
  }

  function clearFocus() {
    if (currentFocus && currentFocus.classList) {
      currentFocus.classList.remove("deck-focus");
    }
    if (currentAncestor && currentAncestor.classList) {
      currentAncestor.classList.remove("deck-focus-ancestor");
    }
    currentFocus = null;
    currentAncestor = null;
  }

  function setGamepadMode(on) {
    gamepadMode = !!on;
    document.documentElement.classList.toggle("deck-gamepad-mode", gamepadMode);
  }

  function focusElement(el, shouldScroll) {
    if (!el || !isVisible(el)) return false;
    if (currentFocus && currentFocus !== el && currentFocus.classList) {
      currentFocus.classList.remove("deck-focus");
    }
    if (currentAncestor && currentAncestor.classList) {
      currentAncestor.classList.remove("deck-focus-ancestor");
    }
    currentFocus = el;
    el.classList.add("deck-focus");

    var card = el.closest(".gcard, .skin-card, .room-card, .record-item, .mod-item, .card");
    if (card && card !== el) {
      currentAncestor = card;
      card.classList.add("deck-focus-ancestor");
    } else {
      currentAncestor = null;
    }

    if (shouldScroll !== false && typeof el.scrollIntoView === "function") {
      try {
        el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "auto" });
      } catch (_) {
        el.scrollIntoView(false);
      }
    }
    updateHintBar();
    return true;
  }

  function ensureFocus(preferMain) {
    var scope = getActiveScope();
    if (currentFocus && isVisible(currentFocus) && scope.contains(currentFocus)) {
      return currentFocus;
    }
    var list = getFocusables(scope);
    if (!list.length) return null;

    var preferred = null;
    if (isModalScope(scope)) {
      preferred =
        list.find(function (el) {
          return (
            el.classList.contains("skin-netdisk-direct") ||
            el.classList.contains("primary") ||
            el.classList.contains("deck-qm-btn")
          );
        }) ||
        list.find(function (el) {
          return (
            !el.classList.contains("pick-x") &&
            !el.classList.contains("close") &&
            !el.classList.contains("modal-close") &&
            !/^(关闭|退出|取消|close)$/i.test((el.getAttribute("aria-label") || el.textContent || "").trim())
          );
        }) ||
        list[0];
    } else if (preferMain !== false) {
      var homePage = document.querySelector(".page-home");
      if (homePage && isVisible(homePage)) {
        preferred = list.find(function (el) {
          return (
            el.tagName === "BUTTON" &&
            homePage.contains(el) &&
            /开始游戏|启动游戏|Launch|Play/i.test((el.textContent || "").trim())
          );
        });
      }
      if (!preferred) {
        var netPage = document.querySelector(".page.network-page");
        if (netPage && isVisible(netPage) && !activeRoomCard) {
          preferred = list.find(function (el) {
            return el.classList && el.classList.contains("room-card");
          });
        }
      }
      if (!preferred) {
        preferred =
          list.find(function (el) {
            return el.closest(".page") && !el.closest("nav, .sidebar, .topbar");
          }) || list[0];
      }
    } else {
      preferred = list[0];
    }
    focusElement(preferred, false);
    return preferred;
  }

  function scheduleAutoFocus(delayMs) {
    if (autoFocusTimer) clearTimeout(autoFocusTimer);
    autoFocusTimer = setTimeout(function () {
      autoFocusTimer = null;
      if (window.__DECK_VKBD__ && window.__DECK_VKBD__.isOpen()) return;
      ensureFocus(true);
    }, delayMs || 90);
  }

  function findScrollable(el) {
    var node = el;
    while (node && node !== document.body && node !== document.documentElement) {
      var st = window.getComputedStyle(node);
      if (st && (st.overflowY === "auto" || st.overflowY === "scroll") && node.scrollHeight > node.clientHeight + 8) {
        return node;
      }
      node = node.parentElement;
    }
    var page = document.querySelector(".page, main, .content");
    if (page && page.scrollHeight > page.clientHeight + 8) return page;
    return document.scrollingElement || document.documentElement;
  }

  function scrollActive(deltaY) {
    var target = findScrollable(currentFocus || getActiveScope());
    if (target) {
      target.scrollTop += deltaY;
    }
  }

  function findSpatialNext(dir) {
    var scope = getActiveScope();
    var list = getFocusables(scope);
    if (!list.length) return null;

    var cur = ensureFocus(true);
    if (!cur) return list[0];

    var cr = cur.getBoundingClientRect();
    var cx = cr.left + cr.width / 2;
    var cy = cr.top + cr.height / 2;
    var curInRooms = !!(cur.closest && cur.closest(".lobby-rooms"));
    var curInChat = !!(cur.closest && cur.closest(".lobby-chat"));
    var isVertical = dir === "up" || dir === "down";

    var best = null;
    var bestScore = Infinity;

    for (var i = 0; i < list.length; i++) {
      var cand = list[i];
      if (cand === cur) continue;
      // Keep vertical navigation inside its own column (rooms vs hall chat); use Left/Right to cross columns
      if (isVertical) {
        if (curInRooms && cand.closest && cand.closest(".lobby-chat")) continue;
        if (curInChat && !(cand.closest && cand.closest(".lobby-chat"))) continue;
      }
      var r = cand.getBoundingClientRect();
      var x = r.left + r.width / 2;
      var y = r.top + r.height / 2;
      var dx = x - cx;
      var dy = y - cy;

      var primary = 0;
      var secondary = 0;
      if (dir === "right") {
        if (dx <= 4) continue;
        primary = dx;
        secondary = Math.abs(dy);
      } else if (dir === "left") {
        if (dx >= -4) continue;
        primary = -dx;
        secondary = Math.abs(dy);
      } else if (dir === "down") {
        if (dy <= 4) continue;
        primary = dy;
        secondary = Math.abs(dx);
      } else if (dir === "up") {
        if (dy >= -4) continue;
        primary = -dy;
        secondary = Math.abs(dx);
      }

      var weight = isVertical ? (curInRooms ? 2.2 : 0.65) : 2.0;
      var score = primary + secondary * weight;
      if (score < bestScore) {
        bestScore = score;
        best = cand;
      }
    }

    // Leaving top bar downward returns cleanly to page content
    if (!best && topBarFocused && dir === "down") {
      topBarFocused = false;
      clearFocus();
      return ensureFocus(true);
    }

    // Pressing Up at the very top of a page (not inside modal/room/chat) enters the top bar (account avatar / friends / inbox)
    if (!best && dir === "up" && !isModalScope(scope) && !topBarFocused && !activeRoomCard && !curInChat) {
      var topScroller = findScrollable(cur);
      var atTop = !topScroller || topScroller.scrollTop <= 6;
      if (atTop) {
        var accBtn = document.querySelector(".topbar .account-chip, .account-chip");
        var topTarget = (accBtn && isVisible(accBtn))
          ? accBtn
          : Array.prototype.find.call(document.querySelectorAll(".topbar .top-right button"), isVisible);
        if (topTarget) {
          topBarFocused = true;
          return topTarget;
        }
      }
    }

    // If moving vertically at the edge of a scrollable region, scroll instead of wrapping immediately
    if (!best && isVertical) {
      var scroller = findScrollable(cur);
      if (scroller) {
        var canDown = scroller.scrollTop + scroller.clientHeight < scroller.scrollHeight - 6;
        var canUp = scroller.scrollTop > 6;
        if (dir === "down" && canDown) {
          scroller.scrollTop += 220;
          return cur;
        }
        if (dir === "up" && canUp) {
          scroller.scrollTop -= 220;
          return cur;
        }
      }
      // Do not wrap out of rooms/chat into the opposite pane on vertical edge
      if (curInRooms || curInChat) {
        return cur;
      }
    }

    if (!best) {
      var idx = list.indexOf(cur);
      if (dir === "down" || dir === "right") {
        best = list[(idx + 1) % list.length];
      } else {
        best = list[(idx - 1 + list.length) % list.length];
      }
    }
    return best;
  }

  function getNavButtons() {
    var raw = document.querySelectorAll(NAV_SELECTOR);
    var items = [];
    for (var i = 0; i < raw.length; i++) {
      if (isVisible(raw[i])) items.push(raw[i]);
    }
    return items;
  }

  function switchTopNav(delta) {
    if (isModalScope(getActiveScope())) return;
    topBarFocused = false;
    clearActiveRoomCard();
    var items = getNavButtons();
    if (!items.length) return;
    var activeIdx = items.findIndex(function (el) {
      return (
        el.classList.contains("is-active") ||
        el.classList.contains("active") ||
        el.getAttribute("aria-current") === "page" ||
        el.getAttribute("aria-selected") === "true"
      );
    });
    if (activeIdx < 0) activeIdx = 0;
    var nextIdx = (activeIdx + delta + items.length) % items.length;
    items[nextIdx].click();
    clearFocus();
    scheduleAutoFocus(80);
  }

  function switchSubTabOrScroll(delta) {
    var scope = getActiveScope();
    if (isModalScope(scope)) return;
    var pageRoot = document.querySelector(".page") || scope;
    var tablist = pageRoot.querySelector("[role='tablist'], .tabs");
    var tabs = tablist
      ? Array.prototype.filter.call(tablist.querySelectorAll("[role='tab'], button"), isVisible)
      : [];
    if (tabs.length >= 2) {
      var idx = tabs.findIndex(function (t) {
        return (
          t.getAttribute("aria-selected") === "true" ||
          t.classList.contains("is-active") ||
          t.classList.contains("active")
        );
      });
      if (idx < 0) idx = 0;
      var next = tabs[(idx + delta + tabs.length) % tabs.length];
      next.click();
      setTimeout(function () {
        focusElement(next, true);
      }, 45);
      return;
    }
    scrollActive(delta * 340);
  }

  function isTextInput(el) {
    if (!el) return false;
    var tag = el.tagName;
    if (tag === "TEXTAREA") return true;
    if (tag === "INPUT") {
      var t = (el.type || "text").toLowerCase();
      return ["text", "password", "search", "email", "url", "number", "tel"].indexOf(t) !== -1;
    }
    return false;
  }

  function isRangeInput(el) {
    return !!(el && el.tagName === "INPUT" && (el.type || "").toLowerCase() === "range");
  }

  function adjustRange(el, delta) {
    var step = parseFloat(el.step) || 1;
    var min = el.min !== "" ? parseFloat(el.min) : 0;
    var max = el.max !== "" ? parseFloat(el.max) : 100;
    var curVal = parseFloat(el.value);
    if (isNaN(curVal)) curVal = min;
    var nextVal = Math.max(min, Math.min(max, curVal + delta * step));
    var desc = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value");
    if (desc && desc.set) desc.set.call(el, String(nextVal));
    else el.value = String(nextVal);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function openQuickMenu() {
    if (!quickMenuBackdrop) {
      quickMenuBackdrop = document.createElement("div");
      quickMenuBackdrop.id = "deck-quick-menu-backdrop";
      quickMenuBackdrop.innerHTML =
        '<div id="deck-quick-menu" role="dialog" aria-label="掌机快捷菜单">' +
        '  <div class="deck-qm-title">Steam Deck 快捷菜单</div>' +
        '  <div class="deck-qm-list">' +
        '    <button type="button" class="deck-qm-btn" data-qm="home">回到首页</button>' +
        '    <button type="button" class="deck-qm-btn" data-qm="account">账号 / 个人中心</button>' +
        '    <button type="button" class="deck-qm-btn" data-qm="friends">打开好友 / 私信</button>' +
        '    <button type="button" class="deck-qm-btn" data-qm="inbox">打开站内信</button>' +
        '    <button type="button" class="deck-qm-btn" data-qm="selfupdate">检查掌机启动器更新</button>' +
        '    <button type="button" class="deck-qm-btn" data-qm="collectlogs">导出排障日志</button>' +
        '    <button type="button" class="deck-qm-btn danger" data-qm="abortlaunch">终止当前游戏启动</button>' +
        '    <button type="button" class="deck-qm-btn" data-qm="reload">刷新启动器界面</button>' +
        '    <button type="button" class="deck-qm-btn danger" data-qm="exit">退出基米包启动器</button>' +
        '    <button type="button" class="deck-qm-btn" data-qm="close">取消</button>' +
        "  </div>" +
        "</div>";
      document.body.appendChild(quickMenuBackdrop);
      quickMenuBackdrop.addEventListener("click", function (ev) {
        var btn = ev.target && ev.target.closest ? ev.target.closest("[data-qm]") : null;
        if (!btn) {
          if (ev.target === quickMenuBackdrop) closeQuickMenu();
          return;
        }
        var act = btn.getAttribute("data-qm");
        closeQuickMenu();
        if (act === "home") {
          var h = document.querySelector('[data-tour="nav-home"]');
          if (h) h.click();
        } else if (act === "account") {
          var a = document.querySelector(".topbar .account-chip, .account-chip");
          if (a) a.click();
        } else if (act === "friends") {
          var f = document.querySelector(
            '[aria-label*="好友"], [title*="好友"], [aria-label*="Friend" i], [title*="Friend" i]'
          );
          if (f) f.click();
        } else if (act === "inbox") {
          var m = document.querySelector(
            '[aria-label*="消息"], [title*="消息"], [aria-label*="站内信"], [aria-label*="Inbox" i], [title*="Inbox" i], [aria-label*="Message" i]'
          );
          if (m) m.click();
        } else if (act === "selfupdate") {
          checkSelfUpdate(true);
        } else if (act === "collectlogs") {
          collectDiagnosticReport();
        } else if (act === "abortlaunch") {
          deckRpc("launch.cancelPreparation", {}).then(function (r) {
            if (!r || !r.ok || !r.data || !r.data.cancelled) {
              return deckRpc("launch.endGame", {});
            }
          }).catch(function () {});
        } else if (act === "reload") {
          window.location.reload();
        } else if (act === "exit") {
          if (window.__DECK_BRIDGE__) {
            window.__DECK_BRIDGE__.callRpc("window.close", {});
          }
          window.close();
        }
      });
    }
    quickMenuBackdrop.classList.add("open");
    clearFocus();
    scheduleAutoFocus(20);
  }

  function closeQuickMenu() {
    if (!quickMenuBackdrop || !quickMenuBackdrop.classList.contains("open")) return false;
    quickMenuBackdrop.classList.remove("open");
    clearFocus();
    scheduleAutoFocus(40);
    return true;
  }

  function deckRpc(command, payload) {
    return fetch("/__deck__/rpc", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        version: 1,
        id: "deck-upd-" + Date.now() + "-" + Math.random().toString(36).slice(2, 7),
        command: command,
        payload: payload || {}
      })
    }).then(function (res) {
      return res.json();
    });
  }

  function formatBytes(n) {
    if (!n || n <= 0) return "";
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
    if (n >= 1024) return Math.round(n / 1024) + " KB";
    return n + " B";
  }

  function stopSelfUpdatePoll() {
    if (updatePollTimer) {
      clearInterval(updatePollTimer);
      updatePollTimer = null;
    }
  }

  function closeDiagDialog() {
    if (!diagBackdrop || !diagBackdrop.classList.contains("open")) return false;
    diagBackdrop.classList.remove("open");
    clearFocus();
    scheduleAutoFocus(40);
    return true;
  }

  function openDiagDialog(title, badge, meta, bodyText) {
    if (!diagBackdrop) {
      diagBackdrop = document.createElement("div");
      diagBackdrop.id = "deck-diag-backdrop";
      diagBackdrop.innerHTML =
        '<div id="deck-diag-dialog" role="dialog" aria-label="排障日志导出">' +
        '  <div class="deck-upd-head">' +
        '    <div class="deck-upd-title"></div>' +
        '    <div class="deck-upd-ver"></div>' +
        '  </div>' +
        '  <div class="deck-upd-meta"></div>' +
        '  <div class="deck-upd-notes" tabindex="0"></div>' +
        '  <div class="deck-upd-actions">' +
        '    <button type="button" class="deck-upd-btn primary" data-diag="close">关闭</button>' +
        '  </div>' +
        '</div>';
      document.body.appendChild(diagBackdrop);
      diagBackdrop.addEventListener("click", function (ev) {
        if (ev.target === diagBackdrop || (ev.target && ev.target.closest && ev.target.closest("[data-diag='close']"))) {
          closeDiagDialog();
        }
      });
    }
    diagBackdrop.querySelector(".deck-upd-title").textContent = title || "排障日志导出";
    diagBackdrop.querySelector(".deck-upd-ver").textContent = badge || "";
    diagBackdrop.querySelector(".deck-upd-meta").textContent = meta || "";
    diagBackdrop.querySelector(".deck-upd-notes").textContent = bodyText || "";
    diagBackdrop.classList.add("open");
    clearFocus();
    scheduleAutoFocus(40);
  }

  function collectDiagnosticReport() {
    openDiagDialog("正在收集排障日志...", "请稍候", "仅收集环境与脱敏报错信息，不包含密码、令牌或存档。", "正在运行环境自检并汇总近期错误日志...");
    deckRpc("diagnostics.collectReport", { copyToDesktop: true })
      .then(function (res) {
        if (!res || !res.ok || !res.data) {
          var errMsg = (res && res.error && res.error.message) || "收集日志失败，请在桌面模式终端运行 python3 ~/HajimiDeck/webui/collect_logs.py";
          openDiagDialog("排障日志收集失败", "ERROR", "", errMsg);
          return;
        }
        var d = res.data;
        var lines = [];
        if (d.desktopPath) lines.push("【桌面副本】" + d.desktopPath);
        if (d.path) lines.push("【日志路径】" + d.path);
        if (!d.path && !d.desktopPath) lines.push("（预览模式未写入磁盘）");
        lines.push("");
        lines.push("【自动诊断摘要】");
        var hs = Array.isArray(d.highlights) ? d.highlights : [];
        for (var i = 0; i < hs.length; i++) {
          lines.push((i + 1) + ". " + hs[i]);
        }
        lines.push("");
        lines.push("请把生成的 .txt 文件发送给开发者排查，内容已自动脱敏。");
        openDiagDialog(
          "排障日志已导出",
          d.overall || "OK",
          d.bytes ? ("文件大小：" + formatBytes(d.bytes) + " · 已自动脱敏") : "已自动脱敏",
          lines.join("\n")
        );
      })
      .catch(function () {
        openDiagDialog(
          "排障日志收集失败",
          "ERROR",
          "",
          "无法连接本地日志接口，请在桌面模式 Konsole 执行：\npython3 ~/HajimiDeck/webui/collect_logs.py"
        );
      });
  }

  function closeSelfUpdateDialog() {
    if (!updateBackdrop || !updateBackdrop.classList.contains("open")) return false;
    if (updateBusy) return true;
    stopSelfUpdatePoll();
    updateBackdrop.classList.remove("open");
    clearFocus();
    scheduleAutoFocus(40);
    return true;
  }

  function renderSelfUpdateStatus(st) {
    if (!updateBackdrop) return;
    var wrap = updateBackdrop.querySelector(".deck-upd-progress-wrap");
    var textEl = updateBackdrop.querySelector(".deck-upd-status");
    var barEl = updateBackdrop.querySelector(".deck-upd-bar-fill");
    var applyBtn = updateBackdrop.querySelector('[data-upd="apply"]');
    var laterBtn = updateBackdrop.querySelector('[data-upd="later"]');
    var state = (st && st.state ? String(st.state) : "idle").toLowerCase();
    var msg = (st && (st.message || st.error)) || "";

    wrap.classList.add("visible");
    textEl.classList.toggle("error", state === "failed" || state === "error");

    var pct = 0;
    if (state === "downloading") {
      if (st.bytesTotal > 0) {
        pct = Math.min(95, Math.round((st.bytesDone / st.bytesTotal) * 100));
        msg = msg || ("正在下载更新包… " + pct + "% (" + formatBytes(st.bytesDone) + " / " + formatBytes(st.bytesTotal) + ")");
      } else {
        pct = 25;
        msg = msg || "正在下载更新包…";
      }
    } else if (state === "verifying") {
      pct = 96;
      msg = msg || "正在校验 SHA-256 完整性…";
    } else if (state === "installing") {
      pct = 98;
      msg = msg || "正在备份旧版并安装更新…";
    } else if (state === "installed" || state === "restarting") {
      pct = 100;
      msg = msg || "更新安装完成！请退出并重新打开启动器以应用新版本。";
    } else if (state === "failed" || state === "error") {
      msg = "更新失败：" + (st.error || st.message || "请检查网络后重试");
    }

    textEl.textContent = msg;
    barEl.style.width = pct + "%";

    var active = state === "checking" || state === "downloading" || state === "verifying" || state === "installing";
    updateBusy = active;
    if (applyBtn) {
      applyBtn.disabled = active;
      if (state === "installed" || state === "restarting") {
        applyBtn.textContent = "关闭启动器";
        applyBtn.setAttribute("data-upd", "exit");
        applyBtn.disabled = false;
      } else if (active) {
        applyBtn.textContent = "正在更新…";
      } else {
        applyBtn.textContent = "立即更新";
        applyBtn.setAttribute("data-upd", "apply");
      }
    }
    if (laterBtn) {
      laterBtn.disabled = active;
      laterBtn.textContent = state === "installed" ? "稍后重启" : "稍后再说";
    }
    if (!active) {
      stopSelfUpdatePoll();
    }
  }

  function startSelfUpdateApply() {
    if (!updateInfo || updateBusy) return;
    updateBusy = true;
    renderSelfUpdateStatus({ state: "downloading", message: "正在启动更新下载…", bytesDone: 0, bytesTotal: 0 });
    deckRpc("deck.selfUpdate.apply", {
      assetName: updateInfo.assetName || "HajimiDeck-WebUI-Release.tar.gz",
      assetUrl: updateInfo.assetUrl || "",
      assetSize: updateInfo.assetSize || 0,
      checksumUrl: updateInfo.checksumUrl || "",
      latestVersion: updateInfo.latestVersion || "",
      tagName: updateInfo.tagName || "",
      targetVersion: updateInfo.latestVersion || updateInfo.tagName || ""
    })
      .then(function (res) {
        if (!res || !res.ok) {
          var errMsg = (res && res.error && res.error.message) || "启动更新失败";
          renderSelfUpdateStatus({ state: "failed", error: errMsg });
          return;
        }
        renderSelfUpdateStatus(res.data || { state: "downloading" });
        stopSelfUpdatePoll();
        updatePollTimer = setInterval(function () {
          deckRpc("deck.selfUpdate.status", {})
            .then(function (sr) {
              if (sr && sr.ok && sr.data) {
                renderSelfUpdateStatus(sr.data);
              }
            })
            .catch(function () {});
        }, 500);
      })
      .catch(function () {
        renderSelfUpdateStatus({ state: "failed", error: "无法连接本地更新服务" });
      });
  }

  function openSelfUpdateDialog(info, manual) {
    updateInfo = info || {};
    if (!updateBackdrop) {
      updateBackdrop = document.createElement("div");
      updateBackdrop.id = "deck-update-backdrop";
      updateBackdrop.innerHTML =
        '<div id="deck-update-dialog" role="dialog" aria-modal="true" aria-label="掌机启动器更新">' +
        '  <div class="deck-upd-head">' +
        '    <div class="deck-upd-title"></div>' +
        '    <div class="deck-upd-ver"></div>' +
        '  </div>' +
        '  <div class="deck-upd-meta"></div>' +
        '  <div class="deck-upd-notes" tabindex="0"></div>' +
        '  <div class="deck-upd-progress-wrap">' +
        '    <div class="deck-upd-status"></div>' +
        '    <div class="deck-upd-bar"><div class="deck-upd-bar-fill"></div></div>' +
        '  </div>' +
        '  <div class="deck-upd-actions">' +
        '    <button type="button" class="deck-upd-btn" data-upd="later">稍后再说</button>' +
        '    <button type="button" class="deck-upd-btn primary" data-upd="apply">立即更新</button>' +
        '  </div>' +
        '</div>';
      document.body.appendChild(updateBackdrop);
      updateBackdrop.addEventListener("click", function (ev) {
        if (ev.target === updateBackdrop) {
          closeSelfUpdateDialog();
          return;
        }
        var btn = ev.target && ev.target.closest ? ev.target.closest("[data-upd]") : null;
        if (!btn || btn.disabled) return;
        var act = btn.getAttribute("data-upd");
        if (act === "later") {
          closeSelfUpdateDialog();
        } else if (act === "apply") {
          startSelfUpdateApply();
        } else if (act === "exit") {
          if (window.__DECK_BRIDGE__) {
            window.__DECK_BRIDGE__.callRpc("window.close", {});
          }
          window.close();
        }
      });
    }

    var titleEl = updateBackdrop.querySelector(".deck-upd-title");
    var verEl = updateBackdrop.querySelector(".deck-upd-ver");
    var metaEl = updateBackdrop.querySelector(".deck-upd-meta");
    var notesEl = updateBackdrop.querySelector(".deck-upd-notes");
    var wrapEl = updateBackdrop.querySelector(".deck-upd-progress-wrap");
    var applyBtn = updateBackdrop.querySelector('[data-upd="apply"], [data-upd="exit"]');
    var laterBtn = updateBackdrop.querySelector('[data-upd="later"]');

    var hasUpdate = !!info.hasUpdate;
    var curVer = String(info.currentVersion || "0.0.0").replace(/^[vV]/, "");
    var newVer = String(info.latestVersion || info.tagName || curVer).replace(/^[vV]/, "");
    titleEl.textContent = hasUpdate ? "发现掌机启动器新版本" : "掌机启动器更新检查";
    verEl.textContent = hasUpdate ? ("v" + curVer + " → v" + newVer) : ("当前 v" + curVer);

    var metaParts = [];
    if (info.publishedAt) metaParts.push("发布时间：" + String(info.publishedAt).slice(0, 10));
    if (info.assetSize > 0) metaParts.push("大小：" + formatBytes(info.assetSize));
    if (info.gameRunning) metaParts.push("游戏运行中，请先退出游戏后再更新");
    metaEl.textContent = metaParts.join(" · ") || (hasUpdate ? "更新前会自动备份当前版本并保留原版组件与存档。" : "");

    if (hasUpdate) {
      notesEl.textContent = (info.notes && String(info.notes).trim()) || "本次发布未附带详细更新日志。";
    } else if (info.error) {
      notesEl.textContent = "检查更新失败：" + info.error;
    } else {
      notesEl.textContent = manual ? "当前已是最新版本，无需更新。" : "";
    }

    wrapEl.classList.remove("visible");
    updateBusy = false;
    if (applyBtn) {
      applyBtn.setAttribute("data-upd", "apply");
      applyBtn.textContent = "立即更新";
      applyBtn.style.display = hasUpdate ? "" : "none";
      applyBtn.disabled = !!info.gameRunning;
    }
    if (laterBtn) {
      laterBtn.disabled = false;
      laterBtn.textContent = hasUpdate ? "稍后再说" : "关闭";
    }

    updateBackdrop.classList.add("open");
    clearFocus();
    scheduleAutoFocus(30);
  }

  function checkSelfUpdate(manual) {
    deckRpc("deck.selfUpdate.check", { manual: !!manual })
      .then(function (res) {
        if (!res || !res.ok || !res.data) {
          if (manual) {
            openSelfUpdateDialog({
              hasUpdate: false,
              currentVersion: "?",
              error: (res && res.error && res.error.message) || "后端暂未启用自动更新服务"
            }, true);
          }
          return;
        }
        var data = res.data;
        if (data.hasUpdate || manual) {
          openSelfUpdateDialog(data, manual);
        }
      })
      .catch(function () {
        if (manual) {
          openSelfUpdateDialog({ hasUpdate: false, currentVersion: "?", error: "无法连接更新检查接口" }, true);
        }
      });
  }

  function openSelectOverlay(sel) {
    if (!sel || !sel.options || !sel.options.length) return;
    selectTarget = sel;
    if (!selectBackdrop) {
      selectBackdrop = document.createElement("div");
      selectBackdrop.id = "deck-select-backdrop";
      selectBackdrop.style.cssText =
        "position:fixed;inset:0 0 var(--deck-bar-h) 0;z-index:99989;background:rgba(8,9,13,0.78);display:none;align-items:center;justify-content:center;";
      selectBackdrop.innerHTML =
        '<div id="deck-quick-menu" role="dialog" aria-label="选择项" style="width:min(460px,90vw);max-height:72vh;overflow-y:auto;">' +
        '  <div class="deck-qm-title" id="deck-select-title">请选择</div>' +
        '  <div class="deck-qm-list" id="deck-select-list"></div>' +
        "</div>";
      document.body.appendChild(selectBackdrop);
      selectBackdrop.addEventListener("click", function (ev) {
        if (ev.target === selectBackdrop) closeSelectOverlay();
      });
    }
    var titleEl = selectBackdrop.querySelector("#deck-select-title");
    var listEl = selectBackdrop.querySelector("#deck-select-list");
    titleEl.textContent = sel.getAttribute("aria-label") || "选择项目";
    listEl.innerHTML = "";
    var activeBtn = null;
    for (var i = 0; i < sel.options.length; i++) {
      (function (idx, opt) {
        if (opt.disabled) return;
        var b = document.createElement("button");
        b.type = "button";
        b.className = "deck-qm-btn";
        b.textContent = (idx === sel.selectedIndex ? "✓ " : "   ") + (opt.textContent || opt.value);
        b.addEventListener("click", function () {
          var target = selectTarget;
          closeSelectOverlay();
          if (target) {
            target.selectedIndex = idx;
            target.dispatchEvent(new Event("input", { bubbles: true }));
            target.dispatchEvent(new Event("change", { bubbles: true }));
            focusElement(target, false);
          }
        });
        listEl.appendChild(b);
        if (idx === sel.selectedIndex) activeBtn = b;
      })(i, sel.options[i]);
    }
    selectBackdrop.style.display = "flex";
    selectBackdrop.classList.add("open");
    clearFocus();
    setTimeout(function () {
      focusElement(activeBtn || listEl.querySelector(".deck-qm-btn"), true);
    }, 20);
  }

  function closeSelectOverlay() {
    if (!selectBackdrop || !selectBackdrop.classList.contains("open")) return false;
    selectBackdrop.classList.remove("open");
    selectBackdrop.style.display = "none";
    var target = selectTarget;
    selectTarget = null;
    clearFocus();
    if (target && isVisible(target)) focusElement(target, false);
    else scheduleAutoFocus(40);
    return true;
  }

  function handleConfirm() {
    var cur = ensureFocus(true);
    if (!cur) return;
    // Enter .room-card / .skin-card inner scope (focus Join or Download button first)
    if (cur.classList && (cur.classList.contains("room-card") || cur.classList.contains("skin-card")) && activeRoomCard !== cur) {
      var isSkinCard = cur.classList.contains("skin-card");
      clearActiveRoomCard();
      activeRoomCard = cur;
      cur.classList.add("deck-room-entered");
      var innerList = getFocusables();
      var primaryRe = isSkinCard
        ? /下载|重新下载|领取|获取|安装|启用|Download|Get|Install/i
        : /加入|进入|Join/i;
      var primaryBtn = innerList.find(function (el) {
        return el.tagName === "BUTTON" && primaryRe.test((el.textContent || "").trim());
      });
      if (primaryBtn || innerList.length) {
        focusElement(primaryBtn || innerList[0], true);
        return;
      }
      clearActiveRoomCard();
    }
    if (isTextInput(cur) && window.__DECK_VKBD__) {
      window.__DECK_VKBD__.open(cur);
      return;
    }
    if (cur.tagName === "SELECT") {
      openSelectOverlay(cur);
      return;
    }
    var clickedTopBar = topBarFocused && cur.closest && !!cur.closest(".topbar");
    cur.click();
    if (clickedTopBar) {
      topBarFocused = false;
      clearFocus();
    }
    setTimeout(function () {
      ensureFocus(true);
      updateHintBar();
    }, 90);
  }

  function handleBack() {
    if (closeDiagDialog()) return;
    if (closeSelfUpdateDialog()) return;
    if (closeSelectOverlay()) return;
    if (closeQuickMenu()) return;
    if (topBarFocused) {
      topBarFocused = false;
      clearFocus();
      scheduleAutoFocus(20);
      return;
    }

    var scope = getActiveScope();
    if (isModalScope(scope)) {
      var closeBtn = scope.querySelector(
        "[aria-label*='关闭'], [aria-label*='Close'], .close, .btn-close, .dialog-close, button[data-cancel]"
      );
      if (closeBtn && isVisible(closeBtn)) {
        closeBtn.click();
      } else {
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      }
      clearFocus();
      scheduleAutoFocus(80);
      return;
    }

    // Exit .room-card / .skin-card inner controls immediately back to the card itself
    if (activeRoomCard) {
      var card = activeRoomCard;
      clearActiveRoomCard();
      if (isVisible(card)) {
        focusElement(card, true);
      } else {
        clearFocus();
        ensureFocus(true);
      }
      return;
    }

    var homeBtn = document.querySelector('[data-tour="nav-home"]');
    var onHome = !!(homeBtn && (homeBtn.classList.contains("is-active") || homeBtn.getAttribute("aria-current") === "page"));
    if (homeBtn && !onHome) {
      homeBtn.click();
      clearFocus();
      scheduleAutoFocus(80);
    } else {
      openQuickMenu();
    }
  }

  function jumpToTopBar() {
    if (isModalScope(getActiveScope())) return;
    if (topBarFocused) {
      topBarFocused = false;
      clearFocus();
      scheduleAutoFocus(20);
      return;
    }
    var topButtons = Array.prototype.filter.call(
      document.querySelectorAll(".topbar .top-right button, .account-chip, [aria-label*='好友'], [aria-label*='消息']"),
      isVisible
    );
    if (topButtons.length) {
      topBarFocused = true;
      focusElement(topButtons[0], true);
    }
  }

  function handleContextShortcut(btn) {
    var scope = getActiveScope();
    var searchRoot = isModalScope(scope) ? scope : (document.querySelector(".page") || scope);
    if (btn === "y") {
      var refreshBtn = Array.prototype.find.call(
        searchRoot.querySelectorAll("button"),
        function (b) {
          if (!isVisible(b) || b.classList.contains("danger")) return false;
          return /刷新|检查更新|Refresh|Reload/i.test((b.textContent || "").trim());
        }
      );
      if (refreshBtn) {
        refreshBtn.click();
        return;
      }
    }
    if (btn === "x") {
      var actionBtn = Array.prototype.find.call(
        searchRoot.querySelectorAll("button"),
        function (b) {
          if (!isVisible(b) || b.classList.contains("danger")) return false;
          return /检查配置|检查联机|检查|备份|Check|Verify|Backup/i.test((b.textContent || "").trim());
        }
      );
      if (actionBtn) {
        actionBtn.click();
        return;
      }
    }
  }

  function dispatchGamepadCommand(cmd, isRepeat) {
    if (!cmd) return;
    var now = performance.now();
    var minGap = (cmd === "lb" || cmd === "rb" || cmd === "lt" || cmd === "rt")
      ? 260
      : (isRepeat ? 95 : 135);
    if (lastDispatch.cmd === cmd && now - lastDispatch.at < minGap) {
      return;
    }
    lastDispatch.cmd = cmd;
    lastDispatch.at = now;
    setGamepadMode(true);

    if (window.__DECK_VKBD__ && window.__DECK_VKBD__.isOpen()) {
      window.__DECK_VKBD__.handleCommand(cmd);
      return;
    }

    if (cmd === "start") {
      if (!closeQuickMenu()) openQuickMenu();
      return;
    }
    if (cmd === "select") {
      jumpToTopBar();
      return;
    }

    if ((cmd === "left" || cmd === "right") && isRangeInput(currentFocus)) {
      adjustRange(currentFocus, cmd === "right" ? 1 : -1);
      return;
    }

    if (cmd === "up" || cmd === "down" || cmd === "left" || cmd === "right") {
      var next = findSpatialNext(cmd);
      if (next) focusElement(next, true);
      return;
    }
    if (cmd === "confirm") {
      handleConfirm();
      return;
    }
    if (cmd === "back") {
      handleBack();
      return;
    }
    if (cmd === "lb") {
      switchTopNav(-1);
      return;
    }
    if (cmd === "rb") {
      switchTopNav(1);
      return;
    }
    if (cmd === "lt") {
      switchSubTabOrScroll(-1);
      return;
    }
    if (cmd === "rt") {
      switchSubTabOrScroll(1);
      return;
    }
    if (cmd === "r_up") {
      scrollActive(-180);
      return;
    }
    if (cmd === "r_down") {
      scrollActive(180);
      return;
    }
    if (cmd === "x" || cmd === "y") {
      handleContextShortcut(cmd);
      return;
    }
  }

  function ensureHintBar() {
    if (hintBar) return;
    hintBar = document.createElement("div");
    hintBar.id = "deck-hint-bar";
    document.body.appendChild(hintBar);
    updateHintBar();
  }

  function updateHintBar() {
    if (!hintBar) return;
    var vkbdOpen = !!(window.__DECK_VKBD__ && window.__DECK_VKBD__.isOpen());
    var confirmText = currentFocus && isTextInput(currentFocus)
      ? "打开键盘"
      : currentFocus && isRangeInput(currentFocus)
      ? "左右调节"
      : currentFocus && currentFocus.classList && currentFocus.classList.contains("room-card")
      ? "操作此房间"
      : currentFocus && currentFocus.classList && currentFocus.classList.contains("skin-card")
      ? "进入皮肤"
      : "确认";
    var key = (vkbdOpen ? "vkbd" : "main") + ":" + confirmText;
    if (key === lastHintKey) return;
    lastHintKey = key;

    if (vkbdOpen) {
      hintBar.innerHTML =
        '<div class="deck-hints-left">' +
        '  <span class="deck-hint-item"><span class="deck-badge badge-a">A</span>输入</span>' +
        '  <span class="deck-hint-item"><span class="deck-badge badge-x">X</span>退格</span>' +
        '  <span class="deck-hint-item"><span class="deck-badge badge-y">Y</span>大小写/符号</span>' +
        '  <span class="deck-hint-item"><span class="deck-badge badge-bumper">Start</span>完成</span>' +
        '  <span class="deck-hint-item"><span class="deck-badge badge-b">B</span>取消</span>' +
        "</div>" +
        '<div class="deck-hints-right"><span class="deck-status-pill">Steam Deck 掌机键盘</span></div>';
      return;
    }
    hintBar.innerHTML =
      '<div class="deck-hints-left">' +
      '  <span class="deck-hint-item"><span class="deck-badge badge-a">A</span>' + confirmText + "</span>" +
      '  <span class="deck-hint-item"><span class="deck-badge badge-b">B</span>返回</span>' +
      '  <span class="deck-hint-item"><span class="deck-badge badge-x">X</span>快捷</span>' +
      '  <span class="deck-hint-item"><span class="deck-badge badge-y">Y</span>刷新</span>' +
      "</div>" +
      '<div class="deck-hints-right">' +
      '  <span class="deck-hint-item"><span class="deck-badge badge-bumper">LB/RB</span>切页</span>' +
      '  <span class="deck-hint-item"><span class="deck-badge badge-bumper">LT/RT</span>子页/翻屏</span>' +
      '  <span class="deck-hint-item"><span class="deck-badge badge-bumper">View</span>顶栏</span>' +
      '  <span class="deck-hint-item"><span class="deck-badge badge-bumper">Menu</span>菜单</span>' +
      "</div>";
  }

  // 1. Backend evdev SSE gamepad events (strictly single-source once received)
  window.addEventListener("deck-gamepad-input", function (ev) {
    var detail = ev && ev.detail ? ev.detail : {};
    if (detail.cmd) {
      if (!backendGamepadActive) {
        backendGamepadActive = true;
        if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
        }
      }
      dispatchGamepadCommand(detail.cmd, !!detail.repeat);
    }
  });

  window.addEventListener("deck-vkbd-state", updateHintBar);

  // Sync focus when user taps touch screen (never wipe focus on accidental trackpad jitter)
  document.addEventListener(
    "click",
    function (e) {
      if (!e.isTrusted) return;
      var el = e.target && e.target.closest ? e.target.closest(FOCUSABLE_SELECTOR) : null;
      if (el && isVisible(el)) {
        if (activeRoomCard && !activeRoomCard.contains(el)) {
          clearActiveRoomCard();
        }
        focusElement(el, false);
      }
    },
    true
  );

  // Keyboard bindings (for desktop testing & external keyboard)
  window.addEventListener(
    "keydown",
    function (e) {
      if (window.__DECK_VKBD__ && window.__DECK_VKBD__.isOpen()) {
        var mapV = {
          ArrowUp: "up",
          ArrowDown: "down",
          ArrowLeft: "left",
          ArrowRight: "right",
          Enter: "confirm",
          Escape: "back",
          Backspace: "x"
        };
        if (mapV[e.key]) {
          e.preventDefault();
          dispatchGamepadCommand(mapV[e.key], e.repeat);
        }
        return;
      }
      var active = document.activeElement;
      if (isTextInput(active)) return;

      var keyMap = {
        ArrowUp: "up",
        ArrowDown: "down",
        ArrowLeft: "left",
        ArrowRight: "right",
        Enter: "confirm",
        Escape: "back",
        "[": "lb",
        "]": "rb",
        PageUp: "lt",
        PageDown: "rt",
        F1: "start",
        Tab: "select"
      };
      if (keyMap[e.key]) {
        e.preventDefault();
        dispatchGamepadCommand(keyMap[e.key], e.repeat);
      }
    },
    true
  );

  // Browser Gamepad API polling (fallback when backend evdev SSE is not active)
  function triggerWithRepeat(name, pressed, now) {
    var st = pollState[name];
    if (pressed) {
      if (!st) {
        pollState[name] = { downAt: now, lastFire: now };
        dispatchGamepadCommand(name, false);
      } else if (now - st.downAt >= REPEAT_INITIAL && now - st.lastFire >= REPEAT_INTERVAL) {
        st.lastFire = now;
        if (name === "up" || name === "down" || name === "left" || name === "right" || name === "r_up" || name === "r_down") {
          dispatchGamepadCommand(name, true);
        }
      }
    } else if (st) {
      delete pollState[name];
    }
  }

  function pollGamepads() {
    if (backendGamepadActive) {
      rafId = 0;
      return;
    }
    var pads = navigator.getGamepads ? navigator.getGamepads() : [];
    var now = performance.now();
    for (var i = 0; i < pads.length; i++) {
      var gp = pads[i];
      if (!gp || !gp.connected) continue;
      var b = gp.buttons || [];
      var ax = gp.axes || [];
      var dead = 0.45;
      var lx = ax[0] || 0;
      var ly = ax[1] || 0;
      var ry = ax[3] || 0;

      triggerWithRepeat("up", (b[12] && b[12].pressed) || ly < -dead, now);
      triggerWithRepeat("down", (b[13] && b[13].pressed) || ly > dead, now);
      triggerWithRepeat("left", (b[14] && b[14].pressed) || lx < -dead, now);
      triggerWithRepeat("right", (b[15] && b[15].pressed) || lx > dead, now);
      triggerWithRepeat("confirm", !!(b[0] && b[0].pressed), now);
      triggerWithRepeat("back", !!(b[1] && b[1].pressed), now);
      triggerWithRepeat("x", !!(b[2] && b[2].pressed), now);
      triggerWithRepeat("y", !!(b[3] && b[3].pressed), now);
      triggerWithRepeat("lb", !!(b[4] && b[4].pressed), now);
      triggerWithRepeat("rb", !!(b[5] && b[5].pressed), now);
      triggerWithRepeat("lt", !!(b[6] && (b[6].pressed || b[6].value > 0.7)), now);
      triggerWithRepeat("rt", !!(b[7] && (b[7].pressed || b[7].value > 0.7)), now);
      triggerWithRepeat("select", !!(b[8] && b[8].pressed), now);
      triggerWithRepeat("start", !!(b[9] && b[9].pressed), now);
      triggerWithRepeat("r_up", ry < -0.45, now);
      triggerWithRepeat("r_down", ry > 0.45, now);
      break;
    }
    rafId = window.requestAnimationFrame(pollGamepads);
  }

    // Lightweight debounced observer (also catches buttons becoming disabled after async load)
  var domObserver = new MutationObserver(function (mutations) {
    if (autoFocusTimer) return;
    for (var i = 0; i < mutations.length; i++) {
      var t = mutations[i].target;
      if (t && t.closest && t.closest("#deck-hint-bar, #deck-vkbd-backdrop")) continue;
      scheduleAutoFocus(220);
      return;
    }
  });

  function boot() {
    setGamepadMode(true);
    ensureHintBar();
    var target = document.body || document.getElementById("root");
    if (target) {
      domObserver.observe(target, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled", "aria-disabled"] });
    }
    scheduleAutoFocus(300);
    setTimeout(function () {
      checkSelfUpdate(false);
    }, 1800);
    rafId = window.requestAnimationFrame(pollGamepads);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

  window.__DECK_GAMEPAD__ = {
    dispatch: dispatchGamepadCommand,
    ensureFocus: ensureFocus,
    setGamepadMode: setGamepadMode,
    openQuickMenu: openQuickMenu
  };
})();
