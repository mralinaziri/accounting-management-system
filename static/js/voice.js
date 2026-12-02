(function () {
  "use strict";

  var box = document.getElementById("voice-entry");
  if (!box) return;
  var textarea = document.getElementById("id_text");
  var startBtn = document.getElementById("voice-start");
  var stopBtn = document.getElementById("voice-stop");
  var status = document.getElementById("voice-status");
  var transcript = document.getElementById("voice-transcript");
  var auto = document.getElementById("voice-auto");
  var form = document.getElementById("quick-entry-form");
  var previewBtn = document.getElementById("quick-preview-button");
  if (!textarea || !startBtn || !stopBtn || !status || !form) return;

  var hasProfile = box.getAttribute("data-has-profile") === "1";
  var transcriptUrl = box.getAttribute("data-transcribe-url");
  var recognition = null;
  var mediaRecorder = null;
  var mediaStream = null;
  var chunks = [];
  var baseText = "";
  var finalSpeech = "";
  var recording = false;
  var manualStop = false;
  var autoSubmitPending = false;

  function setStatus(text, kind) {
    status.textContent = text;
    status.className = "voice-status" + (kind ? " voice-" + kind : "");
  }

  function appendText(text) {
    var clean = (text || "").trim();
    if (!clean) return false;
    var current = textarea.value.trim();
    textarea.value = current ? current + " " + clean : clean;
    textarea.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
  }

  function setRecording(value) {
    recording = value;
    startBtn.hidden = value;
    stopBtn.hidden = !value;
  }

  function maybeSubmit() {
    if (!auto || !auto.checked) return;
    if (!hasProfile || !previewBtn || previewBtn.disabled) {
      setStatus("متن آماده است؛ برای ساخت پیش‌نمایش، تنظیمات AI را کامل کنید.", "warn");
      return;
    }
    if (!textarea.value.trim()) return;
    autoSubmitPending = false;
    setStatus("متن آماده شد؛ پیش‌نمایش ساخته می‌شود…", "ok");
    if (typeof form.requestSubmit === "function") {
      form.requestSubmit(previewBtn);
    } else {
      previewBtn.click();
    }
  }

  function finishVoice() {
    setRecording(false);
    if (transcript) {
      transcript.textContent = finalSpeech
        ? "آخرین گفتار: " + finalSpeech
        : "گفتاری تشخیص داده نشد؛ دوباره تلاش کنید یا متن را تایپ کنید.";
    }
    if (finalSpeech) maybeSubmit();
  }

  function errorText(code) {
    var messages = {
      "not-allowed": "دسترسی به میکروفن داده نشد. در تنظیمات مرورگر یا ویندوز اجازه میکروفن را فعال کنید.",
      "service-not-allowed": "استفاده از میکروفن در این محیط مجاز نیست. با مرورگر Chrome/Edge باز کنید.",
      "audio-capture": "میکروفن پیدا نشد یا در دسترس نیست.",
      network: "تشخیص گفتار مرورگر به اینترنت نیاز دارد و ارتباط برقرار نشد.",
      "no-speech": "صدایی شنیده نشد؛ نزدیک‌تر به میکروفن صحبت کنید.",
      aborted: "ضبط قطع شد."
    };
    return messages[code] || "خطای تشخیص گفتار: " + code;
  }

  function startBrowserRecognition() {
    var Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Speech) return false;
    recognition = new Speech();
    recognition.lang = "fa-IR";
    recognition.continuous = true;
    recognition.interimResults = true;
    finalSpeech = "";
    manualStop = false;
    baseText = textarea.value.trim();
    recognition.onstart = function () {
      setRecording(true);
      setStatus("در حال شنیدن… صحبت کنید و در پایان «پایان و تبدیل» را بزنید.", "ok");
    };
    recognition.onresult = function (event) {
      var finalPart = "";
      var interimPart = "";
      for (var i = event.resultIndex; i < event.results.length; i += 1) {
        var result = event.results[i];
        if (result.isFinal) finalPart += result[0].transcript + " ";
        else interimPart += result[0].transcript + " ";
      }
      if (finalPart) {
        finalSpeech = (finalSpeech + " " + finalPart).trim();
      }
      textarea.value = [baseText, finalSpeech, interimPart.trim()].filter(Boolean).join(" ");
      textarea.dispatchEvent(new Event("input", { bubbles: true }));
      if (transcript) transcript.textContent = interimPart ? "در حال شنیدن: " + interimPart : (finalSpeech ? "شنیده شد: " + finalSpeech : "");
    };
    recognition.onerror = function (event) {
      if (event.error === "aborted" && manualStop) return;
      setStatus(errorText(event.error), "error");
      setRecording(false);
    };
    recognition.onend = function () {
      if (manualStop || !recording) {
        finishVoice();
        return;
      }
      // بعضی مرورگرها بعد از سکوت خودکار متوقف می‌شوند؛ یک بار دوباره وصل می‌شویم.
      try {
        recognition.start();
      } catch (err) {
        finishVoice();
      }
    };
    try {
      recognition.start();
      return true;
    } catch (err) {
      setStatus("شروع تشخیص گفتار ممکن نشد. میکروفن را بررسی کنید.", "error");
      setRecording(false);
      return true;
    }
  }

  function stopBrowserRecognition() {
    manualStop = true;
    if (recognition) {
      try { recognition.stop(); } catch (err) { finishVoice(); }
    }
  }

  function uploadAudio(blob) {
    if (!hasProfile) {
      setStatus("صدا ضبط شد، اما برای تبدیل آن به متن باید تنظیمات AI فعال باشد. متن را دستی وارد کنید.", "warn");
      setRecording(false);
      return;
    }
    var data = new FormData();
    var token = form.querySelector("input[name=csrfmiddlewaretoken]");
    if (token) data.append("csrfmiddlewaretoken", token.value);
    var filename = "voice." + (blob.type.indexOf("mp4") !== -1 ? "mp4" : blob.type.indexOf("ogg") !== -1 ? "ogg" : "webm");
    data.append("audio", blob, filename);
    setStatus("صدا ضبط شد؛ در حال تبدیل به متن…", "ok");
    fetch(transcriptUrl, {
      method: "POST",
      body: data,
      credentials: "same-origin",
      headers: { "X-Requested-With": "XMLHttpRequest" }
    }).then(function (response) {
      return response.json().then(function (payload) { return { ok: response.ok, payload: payload }; });
    }).then(function (result) {
      setRecording(false);
      if (!result.ok || !result.payload.ok) {
        throw new Error(result.payload.error || "تبدیل گفتار انجام نشد.");
      }
      finalSpeech = result.payload.text || "";
      if (appendText(finalSpeech)) {
        if (transcript) transcript.textContent = "متن شنیده‌شده: " + finalSpeech;
        setStatus("متن از صدا نوشته شد؛ پیش‌نمایش آماده می‌شود.", "ok");
        maybeSubmit();
      } else {
        setStatus("سرویس متنی برنگرداند؛ دوباره تلاش کنید.", "warn");
      }
    }).catch(function (error) {
      setRecording(false);
      setStatus(error.message || "تبدیل گفتار انجام نشد.", "error");
    });
  }

  function startMediaRecorder() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      setStatus("این مرورگر ضبط صدا را پشتیبانی نمی‌کند. از Chrome/Edge جدید استفاده کنید.", "error");
      return;
    }
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
      mediaStream = stream;
      chunks = [];
      var mime = "";
      if (window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) {
        mime = "audio/webm;codecs=opus";
      } else if (window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported("audio/mp4")) {
        mime = "audio/mp4";
      }
      mediaRecorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      mediaRecorder.ondataavailable = function (event) {
        if (event.data && event.data.size) chunks.push(event.data);
      };
      mediaRecorder.onstop = function () {
        if (mediaStream) mediaStream.getTracks().forEach(function (track) { track.stop(); });
        var blob = new Blob(chunks, { type: mediaRecorder.mimeType || "audio/webm" });
        if (!blob.size) {
          setRecording(false);
          setStatus("صدایی ضبط نشد؛ دوباره تلاش کنید.", "warn");
          return;
        }
        uploadAudio(blob);
      };
      mediaRecorder.start();
      setRecording(true);
      setStatus("در حال ضبط صدا… صحبت کنید و در پایان «پایان و تبدیل» را بزنید.", "ok");
    }).catch(function (error) {
      var message = error && error.name === "NotAllowedError"
        ? "اجازه میکروفن داده نشد؛ از تنظیمات مرورگر/ویندوز اجازه دهید."
        : "میکروفن در دسترس نیست؛ اتصال و اجازه دسترسی را بررسی کنید.";
      setStatus(message, "error");
    });
  }

  startBtn.addEventListener("click", function () {
    finalSpeech = "";
    if (transcript) transcript.textContent = "";
    var Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (Speech) {
      startBrowserRecognition();
    } else {
      startMediaRecorder();
    }
  });

  stopBtn.addEventListener("click", function () {
    if (recognition && recording) {
      stopBrowserRecognition();
    } else if (mediaRecorder && mediaRecorder.state !== "inactive") {
      setRecording(false);
      setStatus("در حال آماده‌سازی صدا…", "ok");
      mediaRecorder.stop();
    }
  });
})();
