(function () {
  function htmxHeaders(targetSel) {
    var headers = {
      "HX-Request": "true",
      "X-Requested-With": "XMLHttpRequest"
    };
    if (targetSel) {
      headers["HX-Target"] = targetSel;
    }
    return headers;
  }

  function submitWithHtmx(form, evt) {
    var hxPost = form.getAttribute("hx-post");
    var hxGet = form.getAttribute("hx-get");
    if (!hxPost && !hxGet) return;
    evt.preventDefault();

    var targetSel = form.getAttribute("hx-target");
    var target = targetSel ? document.querySelector(targetSel) : null;
    if (!target) return;

    var method = hxPost ? "POST" : "GET";
    var url = hxPost || hxGet || form.action;
    var data = new FormData(form);

    if (method === "GET") {
      var query = new URLSearchParams(data).toString();
      fetch(url + (url.indexOf("?") >= 0 ? "&" : "?") + query, {
        method: "GET",
        headers: htmxHeaders(targetSel),
        credentials: "same-origin"
      }).then(function (resp) {
        return resp.text();
      }).then(function (html) {
        target.innerHTML = html;
      });
      return;
    }

    fetch(url, {
      method: "POST",
      body: data,
      headers: htmxHeaders(targetSel),
      credentials: "same-origin"
    }).then(function (resp) {
      var ct = resp.headers.get("content-type") || "";
      if (ct.indexOf("application/json") >= 0) {
        return resp.json().then(function (obj) { return JSON.stringify(obj, null, 2); });
      }
      return resp.text();
    }).then(function (html) {
      if (typeof html === "string" && html.length > 0 && html[0] === "{") {
        target.textContent = html;
      } else {
        target.innerHTML = html;
      }
    });
  }

  document.addEventListener("submit", function (evt) {
    var form = evt.target;
    if (form && form.tagName === "FORM") submitWithHtmx(form, evt);
  });
})();
