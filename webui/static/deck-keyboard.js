/* HajimiDeck Steam Deck On-Screen Virtual Keyboard
 * Supports gamepad D-pad/stick selection, A confirm, X backspace, Y shift/mode,
 * LB/RB layout switch, Start/Done commit, B cancel.
 * Uses native HTMLInputElement/HTMLTextAreaElement value setter so React 19 controlled inputs update properly.
 */
(function () {
  "use strict";

  if (window.__DECK_VKBD__) return;

  var LAYOUTS = {
    lower: [
      ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "_"],
      ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p", "@", "."],
      ["a", "s", "d", "f", "g", "h", "j", "k", "l", ":", "/"],
      ["SHIFT", "z", "x", "c", "v", "b", "n", "m", "?", "!", "BKSP"],
      ["SYM", "CLEAR", "SPACE", "DONE"]
    ],
    upper: [
      ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "_"],
      ["Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P", "@", "."],
      ["A", "S", "D", "F", "G", "H", "J", "K", "L", ":", "/"],
      ["SHIFT", "Z", "X", "C", "V", "B", "N", "M", "?", "!", "BKSP"],
      ["SYM", "CLEAR", "SPACE", "DONE"]
    ],
    sym: [
      ["!", "@", "#", "$", "%", "^", "&", "*", "(", ")", "+", "="],
      ["[", "]", "{", "}", "<", ">", "|", "\\", ";", "'", "\"", "`"],
      ["~", ",", ".", "?", "/", "-", "_", ":", ".com", "@qq.com", "@gmail.com"],
      ["SHIFT", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "BKSP"],
      ["ABC", "CLEAR", "SPACE", "DONE"]
    ]
  };

  var state = {
    open: false,
    targetEl: null,
    originalValue: "",
    value: "",
    isPassword: false,
    layout: "lower",
    row: 1,
    col: 0
  };

  var backdrop = null;
  var previewEl = null;
  var labelEl = null;
  var modeEl = null;
  var rowsEl = null;

  function setNativeValue(el, val) {
    if (!el) return;
    var proto =
      el.tagName === "TEXTAREA"
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
    var desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && typeof desc.set === "function") {
      desc.set.call(el, val);
    } else {
      el.value = val;
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function ensureDom() {
    if (backdrop) return;
    backdrop = document.createElement("div");
    backdrop.id = "deck-vkbd-backdrop";
    backdrop.innerHTML =
      '<div id="deck-vkbd" role="dialog" aria-label="掌机虚拟键盘">' +
      '  <div class="deck-vkbd-header">' +
      '    <span class="deck-vkbd-label">输入内容</span>' +
      '    <div class="deck-vkbd-preview"><span class="deck-vkbd-text"></span><span class="deck-vkbd-cursor"></span></div>' +
      '    <span class="deck-vkbd-mode">小写</span>' +
      "  </div>" +
      '  <div class="deck-vkbd-rows"></div>' +
      "</div>";
    document.body.appendChild(backdrop);
    labelEl = backdrop.querySelector(".deck-vkbd-label");
    previewEl = backdrop.querySelector(".deck-vkbd-text");
    modeEl = backdrop.querySelector(".deck-vkbd-mode");
    rowsEl = backdrop.querySelector(".deck-vkbd-rows");

    backdrop.addEventListener("click", function (e) {
      if (e.target === backdrop) {
        close(false);
      }
    });
  }

  function keyLabel(key) {
    if (key === "SHIFT") return state.layout === "upper" ? "⇧ 大写" : "⇧ 小写";
    if (key === "BKSP") return "⌫ 退格";
    if (key === "SPACE") return "空格";
    if (key === "SYM") return "#+= 符号";
    if (key === "ABC") return "ABC";
    if (key === "CLEAR") return "清空";
    if (key === "DONE") return "✓ 完成";
    return key;
  }

  function render() {
    if (!backdrop) return;
    var rows = LAYOUTS[state.layout];
    if (state.row >= rows.length) state.row = rows.length - 1;
    if (state.row < 0) state.row = 0;
    if (state.col >= rows[state.row].length) state.col = rows[state.row].length - 1;
    if (state.col < 0) state.col = 0;

    previewEl.textContent = state.isPassword
      ? "•".repeat(state.value.length)
      : state.value;
    modeEl.textContent =
      state.layout === "lower" ? "小写 (Y 切大写)" :
      state.layout === "upper" ? "大写 (Y 切小写)" : "符号 (LB/RB 切字母)";

    rowsEl.innerHTML = "";
    rows.forEach(function (rKeys, rIdx) {
      var rowDiv = document.createElement("div");
      rowDiv.className = "deck-vkbd-row";
      rKeys.forEach(function (key, cIdx) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "deck-vkbd-key";
        if (key === "SPACE") btn.classList.add("space");
        else if (key === "SHIFT" || key === "BKSP" || key === "SYM" || key === "ABC" || key === "CLEAR")
          btn.classList.add("wide");
        if (key === "DONE") btn.classList.add("wide", "accent");
        if (rIdx === state.row && cIdx === state.col) btn.classList.add("active");
        btn.textContent = keyLabel(key);
        btn.addEventListener("click", function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          state.row = rIdx;
          state.col = cIdx;
          activateKey(key);
        });
        rowDiv.appendChild(btn);
      });
      rowsEl.appendChild(rowDiv);
    });
  }

  function activateKey(key) {
    if (key === "SHIFT") {
      state.layout = state.layout === "upper" ? "lower" : "upper";
      render();
      return;
    }
    if (key === "SYM") {
      state.layout = "sym";
      render();
      return;
    }
    if (key === "ABC") {
      state.layout = "lower";
      render();
      return;
    }
    if (key === "BKSP") {
      state.value = state.value.slice(0, -1);
      setNativeValue(state.targetEl, state.value);
      render();
      return;
    }
    if (key === "CLEAR") {
      state.value = "";
      setNativeValue(state.targetEl, state.value);
      render();
      return;
    }
    if (key === "SPACE") {
      state.value += " ";
      setNativeValue(state.targetEl, state.value);
      render();
      return;
    }
    if (key === "DONE") {
      close(true);
      return;
    }
    state.value += key;
    setNativeValue(state.targetEl, state.value);
    render();
  }

  function open(inputEl) {
    ensureDom();
    state.targetEl = inputEl;
    state.value = inputEl && typeof inputEl.value === "string" ? inputEl.value : "";
    state.originalValue = state.value;
    state.isPassword = !!(inputEl && inputEl.type === "password");
    state.layout = "lower";
    state.row = 1;
    state.col = 0;
    state.open = true;

    var placeholder =
      (inputEl && (inputEl.getAttribute("placeholder") || inputEl.getAttribute("aria-label"))) ||
      "输入内容";
    labelEl.textContent = placeholder;

    backdrop.classList.add("open");
    render();
    window.dispatchEvent(new CustomEvent("deck-vkbd-state", { detail: { open: true } }));
  }

  function close(commit) {
    if (!state.open) return;
    if (state.targetEl) {
      setNativeValue(state.targetEl, commit ? state.value : state.originalValue);
    }
    state.open = false;
    if (backdrop) backdrop.classList.remove("open");
    var el = state.targetEl;
    state.targetEl = null;
    if (el && typeof el.blur === "function") {
      try { el.blur(); } catch (_) {}
    }
    window.dispatchEvent(new CustomEvent("deck-vkbd-state", { detail: { open: false } }));
  }

  function handleCommand(cmd) {
    if (!state.open) return false;
    var rows = LAYOUTS[state.layout];
    if (cmd === "up") {
      state.row = (state.row - 1 + rows.length) % rows.length;
      state.col = Math.min(state.col, rows[state.row].length - 1);
      render();
      return true;
    }
    if (cmd === "down") {
      state.row = (state.row + 1) % rows.length;
      state.col = Math.min(state.col, rows[state.row].length - 1);
      render();
      return true;
    }
    if (cmd === "left") {
      state.col = (state.col - 1 + rows[state.row].length) % rows[state.row].length;
      render();
      return true;
    }
    if (cmd === "right") {
      state.col = (state.col + 1) % rows[state.row].length;
      render();
      return true;
    }
    if (cmd === "confirm") {
      var key = rows[state.row][state.col];
      activateKey(key);
      return true;
    }
    if (cmd === "x") {
      activateKey("BKSP");
      return true;
    }
    if (cmd === "y") {
      state.layout = state.layout === "lower" ? "upper" : state.layout === "upper" ? "sym" : "lower";
      render();
      return true;
    }
    if (cmd === "lb" || cmd === "rb") {
      state.layout = state.layout === "sym" ? "lower" : "sym";
      render();
      return true;
    }
    if (cmd === "start") {
      close(true);
      return true;
    }
    if (cmd === "back") {
      close(false);
      return true;
    }
    return true;
  }

  window.__DECK_VKBD__ = {
    open: open,
    close: close,
    isOpen: function () { return state.open; },
    handleCommand: handleCommand
  };
})();
