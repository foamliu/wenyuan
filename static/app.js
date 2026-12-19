/* 先论空间 · 站点脚本 */
(function () {
  "use strict";

  /* 复制引用 / 任意 data-copy-target 指向的元素文本 */
  document.addEventListener("click", async function (event) {
    var btn = event.target.closest("[data-copy-target]");
    if (!btn) return;
    var node = document.getElementById(btn.getAttribute("data-copy-target"));
    if (!node) return;
    var text = node.innerText || node.textContent || "";
    var original = btn.textContent;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
      } else {
        var area = document.createElement("textarea");
        area.value = text;
        area.setAttribute("readonly", "");
        area.style.position = "fixed";
        area.style.left = "-9999px";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        document.body.removeChild(area);
      }
      btn.textContent = "已复制 ✓";
    } catch (err) {
      btn.textContent = "复制失败，请手动选择";
    }
    window.setTimeout(function () { btn.textContent = original; }, 1800);
  });

  /* PDF 预览按需加载 */
  document.addEventListener("click", function (event) {
    var btn = event.target.closest("[data-load-pdf]");
    if (!btn) return;
    var holder = btn.parentElement;
    if (!holder) return;
    var src = holder.getAttribute("data-pdf-src");
    if (!src) return;
    var frame = document.createElement("iframe");
    frame.className = "pdf-frame";
    frame.setAttribute("title", "PDF 预览");
    frame.setAttribute("src", src);
    holder.replaceWith(frame);
  });

  /* 危险操作确认 */
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var message = form.getAttribute("data-confirm");
    if (message && !window.confirm(message)) {
      event.preventDefault();
    }
  });

  /* 提交按钮防重复点击 */
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (form.method && form.method.toLowerCase() === "post" && !form.hasAttribute("data-allow-double")) {
      var btn = form.querySelector("button[type=submit]");
      if (btn) {
        window.setTimeout(function () {
          btn.disabled = true;
          btn.textContent = "处理中…";
        }, 10);
      }
    }
  });
})();
