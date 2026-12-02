(function () {
  "use strict";

  document.querySelectorAll("[data-confirm]").forEach(function (el) {
    el.addEventListener("submit", function (event) {
      if (!window.confirm(el.getAttribute("data-confirm"))) {
        event.preventDefault();
      }
    });
  });

  document.querySelectorAll(".message").forEach(function (el) {
    var close = document.createElement("button");
    close.type = "button";
    close.textContent = "×";
    close.className = "message-close";
    close.setAttribute("aria-label", "بستن");
    close.style.cssText = "float:left;border:0;background:transparent;font-size:1.1rem;cursor:pointer;color:inherit";
    close.addEventListener("click", function () { el.remove(); });
    el.appendChild(close);
  });

  document.querySelectorAll("[data-zoom]").forEach(function (img) {
    img.addEventListener("click", function () {
      var dialog = document.getElementById("image-dialog");
      var target = document.getElementById("zoom-target");
      if (!dialog || !target) return;
      target.src = img.getAttribute("data-zoom");
      if (typeof dialog.showModal === "function") dialog.showModal();
    });
  });

  document.querySelectorAll("[data-copy]").forEach(function (button) {
    button.addEventListener("click", function () {
      var target = document.querySelector(button.getAttribute("data-copy"));
      if (!target) return;
      var text = target.value || target.textContent;
      if (navigator.clipboard) {
        navigator.clipboard.writeText(text).then(function () {
          button.textContent = "کپی شد";
          setTimeout(function () { button.textContent = "کپی متن"; }, 1500);
        });
      } else {
        target.select();
        document.execCommand("copy");
      }
    });
  });

  document.querySelectorAll("[data-file-name]").forEach(function (input) {
    input.addEventListener("change", function () {
      var label = document.getElementById(input.getAttribute("data-file-name"));
      if (label) label.textContent = input.files && input.files.length ? Array.from(input.files).map(function (f) { return f.name; }).join("، ") : "";
    });
  });

  // ---- مبلغ به حروف و جداکننده هزارگان، هم‌زمان با تایپ
  var PERSIAN = "۰۱۲۳۴۵۶۷۸۹";
  var ONES = ["", "یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "نه"];
  var TEENS = ["ده", "یازده", "دوازده", "سیزده", "چهارده", "پانزده", "شانزده", "هفده", "هجده", "نوزده"];
  var TENS = ["", "", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود"];
  var HUNDREDS = ["", "صد", "دویست", "سیصد", "چهارصد", "پانصد", "ششصد", "هفتصد", "هشتصد", "نهصد"];
  var SCALES = ["", "هزار", "میلیون", "میلیارد", "هزار میلیارد", "میلیون میلیارد"];

  function persianDigits(text) {
    return String(text).replace(/\d/g, function (d) { return PERSIAN[+d]; });
  }

  function underThousand(number) {
    var parts = [];
    var hundreds = Math.floor(number / 100);
    var rest = number % 100;
    if (hundreds) parts.push(HUNDREDS[hundreds]);
    if (rest) {
      if (rest < 10) parts.push(ONES[rest]);
      else if (rest < 20) parts.push(TEENS[rest - 10]);
      else {
        var tens = Math.floor(rest / 10);
        var ones = rest % 10;
        parts.push(TENS[tens]);
        if (ones) parts.push(ONES[ones]);
      }
    }
    return parts;
  }

  function numberToWords(number) {
    number = Math.floor(Math.abs(number));
    if (!number) return "صفر";
    var groups = [];
    while (number) { groups.push(number % 1000); number = Math.floor(number / 1000); }
    var phrases = [];
    for (var index = groups.length - 1; index >= 0; index--) {
      if (!groups[index]) continue;
      var phrase = underThousand(groups[index]).join(" و ");
      if (index) phrase += " " + SCALES[index];
      phrases.push(phrase);
    }
    return phrases.join(" و ");
  }

  function moneyWords(value, currency) {
    var cleaned = String(value || "")
      .replace(/[۰-۹]/g, function (d) { return String(PERSIAN.indexOf(d)); })
      .replace(/[٠-٩]/g, function (d) { return String(d.charCodeAt(0) - 0x0660); })
      .replace(/[،,٬\s]/g, "");
    if (!cleaned) return "";
    var amount = parseFloat(cleaned);
    if (isNaN(amount)) return "";
    var groupedNumber = persianDigits(amount.toLocaleString("en-US", { maximumFractionDigits: 0 }));
    var text = numberToWords(amount) + " " + (currency || "تومان");
    return groupedNumber + " " + (currency || "تومان") + " — " + text;
  }

  document.querySelectorAll(".money-input").forEach(function (input) {
    var hint = document.createElement("div");
    hint.className = "money-words";
    hint.setAttribute("aria-live", "polite");
    input.insertAdjacentElement("afterend", hint);
    var currency = input.getAttribute("data-currency") || document.body.getAttribute("data-currency") || "تومان";
    var update = function () {
      var value = moneyWords(input.value, currency);
      hint.textContent = value;
      hint.style.display = value ? "block" : "none";
    };
    input.addEventListener("input", update);
    update();
  });

  // ---- پیشنهاد مشتری مشابه هنگام تایپ نام
  document.querySelectorAll("input[data-customer-name]").forEach(function (input) {
    var box = document.createElement("div");
    box.className = "suggest-list";
    box.style.display = "none";
    input.insertAdjacentElement("afterend", box);
    var timer = null;
    var render = function (items) {
      box.innerHTML = "";
      if (!items.length) { box.style.display = "none"; return; }
      var title = document.createElement("div");
      title.className = "card-sub";
      title.textContent = "مشتری مشابه موجود است — اگر همان است، به‌جای ثبت جدید انتخابش کنید:";
      box.appendChild(title);
      items.forEach(function (item) {
        var link = document.createElement("a");
        link.href = item.url;
        link.className = "suggest-item";
        link.textContent = item.name + (item.phone ? " — " + item.phone : "");
        box.appendChild(link);
      });
      box.style.display = "block";
    };
    input.addEventListener("input", function () {
      clearTimeout(timer);
      var query = input.value.trim();
      if (query.length < 2) { render([]); return; }
      timer = setTimeout(function () {
        fetch("/customers/suggest/?q=" + encodeURIComponent(query))
          .then(function (response) { return response.json(); })
          .then(function (data) { render(data.suggestions || []); })
          .catch(function () { render([]); });
      }, 250);
    });
  });

  var scan = document.getElementById("receipt-image");
  if (scan) {
    scan.addEventListener("change", function () {
      var preview = document.getElementById("receipt-preview");
      if (!preview || !scan.files || !scan.files[0]) return;
      preview.src = URL.createObjectURL(scan.files[0]);
      preview.style.display = "block";
    });
  }
})();
