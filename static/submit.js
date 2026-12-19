/* 提交页：摘要字数统计、文件合法性提示 */
(function () {
  "use strict";

  function onReady(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn);
    } else {
      fn();
    }
  }

  onReady(function () {
    var abstract = document.getElementById("abstract");
    var counter = document.getElementById("abstract-count");
    if (abstract && counter) {
      var update = function () { counter.textContent = abstract.value.length; };
      abstract.addEventListener("input", update);
      update();
    }

    var fileInput = document.getElementById("pdf");
    var info = document.getElementById("file-info");
    var drop = fileInput ? fileInput.closest(".file-drop") : null;
    var maxMb = drop ? parseInt(drop.getAttribute("data-max") || "50", 10) : 50;
    if (fileInput && info) {
      fileInput.addEventListener("change", function () {
        var file = fileInput.files && fileInput.files[0];
        if (!file) {
          info.textContent = "未选择文件";
          info.style.color = "";
          return;
        }
        var mb = file.size / (1024 * 1024);
        var text = file.name + " · " + mb.toFixed(2) + " MB";
        if (!/\.pdf$/i.test(file.name)) {
          info.textContent = text + " — 只接受 .pdf 文件";
          info.style.color = "#a4161a";
        } else if (mb > maxMb) {
          info.textContent = text + " — 超过 " + maxMb + " MB 限制";
          info.style.color = "#a4161a";
        } else {
          info.textContent = text + " — 可以提交";
          info.style.color = "#1f6f43";
        }
      });
    }

    var title = document.getElementById("title");
    if (title) {
      title.focus();
    }
  });
})();
