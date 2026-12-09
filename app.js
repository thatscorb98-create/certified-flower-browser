/* CERTIFIED Cleveland menu browser.
   Reads data/strains.json (written by scripts/scrape). No build step.
   Shows every product class on the rec menu, not just flower. */
(function () {
  "use strict";

  var LOCAL_DATA = "data/strains.json";
  var REMOTE_DATA = "https://raw.githubusercontent.com/thatscorb98-create/certified-flower-browser/main/data/strains.json";

  var EFFECTS = [
    ["relaxed", "Relaxed"],
    ["happy", "Happy"],
    ["euphoric", "Euphoric"],
    ["energetic", "Energetic"],
    ["focused", "Focused"],
    ["creative", "Creative"],
    ["sleepy", "Sleepy"],
    ["hungry", "Hungry"],
  ];

  var CLASS_ORDER = ["Flower", "Pre-Roll", "Vape", "Edible", "Concentrate", "Beverage", "Tincture", "Topical", "Other"];

  var state = {
    data: [],
    meta: {},
    live: false,
    q: "",
    klass: "",
    type: "",
    effects: [],
    inStock: false,
    onSale: false,
    isNew: false,
    brand: "",
    weight: "",
    min: null,
    max: null,
    sort: "match",
    deal: null,
    filtered: [],
  };

  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

  var $ = function (id) { return document.getElementById(id); };
  var grid = $("grid");
  var esc = function (s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };
  var money = function (v) {
    if (v == null || isNaN(v)) return "—";
    return "$" + Number(v).toFixed(2).replace(/\.00$/, "");
  };
  var perG = function (v) {
    if (v == null || isNaN(v)) return "";
    return "$" + Number(v).toFixed(2) + "/g";
  };
  var grams = function (v) {
    if (v == null || isNaN(v)) return "";
    return (Math.round(Number(v) * 100) / 100) + " g";
  };

  function typeClass(t) {
    var s = (t || "").toLowerCase();
    if (s.indexOf("indica") === 0) return "indica";
    if (s.indexOf("sativa") === 0) return "sativa";
    if (s.indexOf("hybrid") === 0) return "hybrid";
    return "";
  }

  function klassOf(item) {
    return item.product_class || item.category || "Other";
  }

  function imageFor(item) {
    return item.image_local || item.image_url || "";
  }

  function initialOf(name) {
    var m = String(name || "?").match(/[A-Za-z0-9]/);
    return m ? m[0].toUpperCase() : "?";
  }

  function noPhotoHTML(strain) {
    return '<div class="nophoto"><span class="init">' + esc(initialOf(strain)) +
      '</span><span class="nolabel">no photo</span></div>';
  }

  /* ---------- effect match ---------- */

  function effectsOf(item) {
    return item.effects && typeof item.effects === "object" ? item.effects : null;
  }

  function matchScore(item) {
    if (!state.effects.length) return null;
    var e = effectsOf(item);
    if (!e) return null;
    var sum = 0;
    for (var i = 0; i < state.effects.length; i++) {
      sum += Number(e[state.effects[i]] || 0);
    }
    return Math.round(sum / state.effects.length);
  }

  function potencyLine(item) {
    var parts = [];
    if (item.thc_percent != null) parts.push("THC " + Number(item.thc_percent).toFixed(1) + "%");
    if (item.thc_mg != null) parts.push(Number(item.thc_mg).toFixed(1).replace(/\.0$/, "") + " mg THC");
    if (item.terpenes_percent != null) parts.push(Number(item.terpenes_percent).toFixed(2) + "% terpenes");
    return parts.join(" · ");
  }

  /* ---------- cards ---------- */

  function cardHTML(item) {
    var stem = imageFor(item);
    var fallback = item.image_url && item.image_url !== stem ? item.image_url : "";
    var badges = [];
    if (item.is_new) badges.push(["New", "new"]);
    (item.badges || []).forEach(function (b) {
      var cls = /staff/i.test(b) ? "staff" : /new/i.test(b) ? "new" : "deal";
      badges.push([b, cls]);
    });
    badges = badges.slice(0, 2);
    var badgeHtml = badges
      .map(function (b) { return '<span class="badge ' + b[1] + '">' + esc(b[0]) + "</span>"; })
      .join("");
    var img = stem
      ? '<img src="' + esc(stem) + '"' + (fallback ? ' data-fallback="' + esc(fallback) + '"' : "") +
        ' alt="' + esc(item.strain + " " + klassOf(item)) + '" loading="lazy" decoding="async">'
      : noPhotoHTML(item.strain);
    var score = matchScore(item);
    var matchHtml = score != null
      ? '<span class="match' + (score >= 75 ? " high" : "") + '">' + score + "% match</span>"
      : "";
    var klass = klassOf(item);
    var klassTag = '<span class="tag klass">' + esc(klass) + "</span>";
    var typeTag = item.strain_type
      ? '<span class="tag ' + typeClass(item.strain_type) + '">' + esc(item.strain_type) + "</span>"
      : "";
    var thc = item.thc_percent != null
      ? '<span class="tag weed">' + esc(Number(item.thc_percent).toFixed(1)) + "% THC</span>"
      : item.thc_mg != null
        ? '<span class="tag weed">' + esc(Number(item.thc_mg).toFixed(1).replace(/\.0$/, "")) + " mg</span>"
        : "";
    var w = item.weight_g != null ? '<span class="tag">' + grams(item.weight_g) + "</span>" : "";
    var out = item.in_stock === false ? '<span class="tag out">Sold out</span>' : "";
    var was = item.original_price
      ? '<span class="was">' + money(item.original_price) + "</span>"
      : "";
    return (
      '<button class="card" data-id="' + esc(item.id) + '" aria-label="' +
      esc(item.strain + " by " + (item.brand || "") + ", " + money(item.price)) + '">' +
      '<div class="thumb">' + img + matchHtml +
      (badgeHtml ? '<div class="badges">' + badgeHtml + "</div>" : "") +
      "</div>" +
      '<div class="card-body">' +
      '<div class="brandname">' + esc(item.brand || "Unknown brand") + "</div>" +
      '<div class="strain">' + esc(item.strain) + "</div>" +
      '<div class="meta">' + klassTag + typeTag + w + thc + out + "</div>" +
      '<div class="price-row"><span class="price">' + money(item.price) + "</span>" + was +
      '<span class="perg">' + perG(item.price_per_gram) + "</span></div>" +
      "</div></button>"
    );
  }

  /* ---------- deals ---------- */

  function dealWhen(deal) {
    var parts = [];
    if (deal.days && deal.days.length && deal.days.length < 7) {
      parts.push(deal.days.map(function (d) { return DAYS[d]; }).join(", "));
    }
    if (deal.end) {
      var end = new Date(deal.end);
      parts.push("ends " + end.toLocaleDateString(undefined, { day: "numeric", month: "short" }));
    } else if (deal.start) {
      var start = new Date(deal.start);
      parts.push("from " + start.toLocaleDateString(undefined, { day: "numeric", month: "short" }));
    }
    return parts.join(" · ") || "This week";
  }

  function dealCovers(deal) {
    var label = deal.label.toLowerCase();
    if (label.indexOf("storewide") > -1) return "All products";
    if (label.indexOf("halves") > -1) return "14 g flower";
    if (/\d+(\.\d+)?\s*g\b/.test(label)) return "Selected weights";
    var brands = {};
    state.data.forEach(function (i) { if (i.brand) brands[i.brand.toLowerCase()] = i.brand; });
    var named = Object.keys(brands).filter(function (b) { return label.indexOf(b.split(" ")[0]) > -1; });
    if (named.length) return named.map(function (b) { return brands[b]; }).join(", ");
    return "Selected products";
  }

  function renderDeals() {
    var deals = (state.meta && state.meta.deals) || [];
    $("dealsWrap").hidden = deals.length === 0;
    if (!deals.length) return;
    $("deals").innerHTML = deals.map(function (d, i) {
      var active = state.deal === d.label;
      return '<button class="deal-card" data-deal="' + i + '" aria-pressed="' + active + '">' +
        '<div class="deal-name">' + esc(d.label) + "</div>" +
        '<div class="deal-when">' + esc(dealWhen(d)) + "</div>" +
        '<div class="deal-covers">' + esc(dealCovers(d)) + "</div>" +
        '<div class="deal-count">' + d.count + " items qualify</div></button>";
    }).join("");
    $("clearDeal").hidden = !state.deal;
  }

  function dealIds() {
    if (!state.deal) return null;
    var deal = ((state.meta && state.meta.deals) || []).find(function (d) { return d.label === state.deal; });
    return deal ? deal.product_ids : null;
  }

  /* ---------- filtering ---------- */

  function matches(item) {
    var ids = dealIds();
    if (ids && ids.indexOf(item.id) === -1) return false;
    if (state.q) {
      var hay = (item.strain + " " + (item.brand || "") + " " + (item.product_line || "") + " " +
        klassOf(item) + " " + (item.subcategory || "")).toLowerCase();
      if (hay.indexOf(state.q) === -1) return false;
    }
    if (state.klass && klassOf(item) !== state.klass) return false;
    if (state.type && (item.strain_type || "").toLowerCase().indexOf(state.type) !== 0) return false;
    if (state.inStock && !item.in_stock) return false;
    if (state.onSale && !item.original_price) return false;
    if (state.isNew && !item.is_new) return false;
    if (state.brand && item.brand !== state.brand) return false;
    if (state.weight) {
      var w = item.weight_g;
      if (state.weight === "3.5") { if (!(w >= 3.2 && w <= 3.8)) return false; }
      else if (state.weight === "14") { if (!(w >= 13 && w <= 15)) return false; }
      else if (state.weight === "other") { if (w >= 3.2 && w <= 3.8) return false; if (w >= 13 && w <= 15) return false; }
    }
    if (state.min != null || state.max != null) {
      var p = item.price;
      if (p == null) return false;
      if (state.min != null && p < state.min) return false;
      if (state.max != null && p > state.max) return false;
    }
    return true;
  }

  function sortList(list) {
    var s = state.sort;
    if (s === "match" && !state.effects.length) s = "pergram";
    return list.sort(function (a, b) {
      if (s === "match") {
        var am = matchScore(a) || 0, bm = matchScore(b) || 0;
        if (bm !== am) return bm - am;
        return (a.price_per_gram == null ? 1e9 : a.price_per_gram) -
          (b.price_per_gram == null ? 1e9 : b.price_per_gram);
      }
      if (s === "pergram") {
        var ag = a.price_per_gram == null ? 1e9 : a.price_per_gram;
        var bg = b.price_per_gram == null ? 1e9 : b.price_per_gram;
        return ag - bg;
      }
      if (s === "price") return (a.price || 1e9) - (b.price || 1e9);
      if (s === "thc") {
        var at = a.thc_percent != null ? a.thc_percent : -1;
        var bt = b.thc_percent != null ? b.thc_percent : -1;
        return bt - at;
      }
      if (s === "name") return a.strain.localeCompare(b.strain);
      if (s === "newest") return (Number(b.created_at) || 0) - (Number(a.created_at) || 0);
      return 0;
    });
  }

  function render() {
    state.filtered = sortList(state.data.filter(matches));
    grid.innerHTML = state.filtered.map(cardHTML).join("");
    $("empty").hidden = state.filtered.length > 0;
    var total = state.data.length;
    var fresh = state.filtered.length === total && !state.deal;
    var bits = [];
    if (state.deal) bits.push(state.filtered.length + " items in “" + state.deal + "”");
    else if (fresh) bits.push(total + " products on the menu");
    else bits.push(state.filtered.length + " of " + total + " products");
    if (state.effects.length) {
      bits.push("sorted for " + state.effects.map(labelOfEffect).join(" + ").toLowerCase());
    }
    $("count").textContent = bits.join(" · ");
    var cheapest = state.filtered.reduce(function (best, it) {
      return it.price_per_gram != null && (best == null || it.price_per_gram < best)
        ? it.price_per_gram : best;
    }, null);
    $("priceline").textContent = cheapest ? "best " + perG(cheapest) : "";
    var active = [state.brand, state.weight, state.min, state.max].filter(function (v) {
      return v !== "" && v !== null && v !== undefined;
    }).length;
    $("filterCount").hidden = active === 0;
    $("filterCount").textContent = active;
    $("clearEffects").hidden = state.effects.length === 0;
  }

  function labelOfEffect(key) {
    var found = EFFECTS.find(function (e) { return e[0] === key; });
    return found ? found[1] : key;
  }

  /* ---------- chips ---------- */

  function buildClassChips() {
    var counts = {};
    state.data.forEach(function (it) {
      var k = klassOf(it);
      counts[k] = (counts[k] || 0) + 1;
    });
    var defs = [{ v: "", label: "All", n: state.data.length }];
    CLASS_ORDER.forEach(function (c) {
      if (counts[c]) defs.push({ v: c, label: c, n: counts[c] });
    });
    Object.keys(counts).sort().forEach(function (c) {
      if (CLASS_ORDER.indexOf(c) === -1) defs.push({ v: c, label: c, n: counts[c] });
    });
    $("classChips").innerHTML = defs.map(function (d) {
      return '<button class="chip" data-class="' + esc(d.v) + '" aria-pressed="' + (state.klass === d.v) +
        '">' + esc(d.label) + ' <span class="n">' + d.n + "</span></button>";
    }).join("");
  }

  function buildEffectChips() {
    $("effectChips").innerHTML = EFFECTS.map(function (e) {
      return '<button class="chip effect" data-effect="' + e[0] + '" aria-pressed="' +
        (state.effects.indexOf(e[0]) > -1) + '">' + e[1] + "</button>";
    }).join("");
  }

  function buildTypeChips() {
    var counts = { indica: 0, sativa: 0, hybrid: 0 };
    state.data.forEach(function (it) {
      var t = (it.strain_type || "").toLowerCase();
      Object.keys(counts).forEach(function (k) { if (t.indexOf(k) === 0) counts[k]++; });
    });
    var defs = [
      { v: "", label: "All", n: state.data.length },
      { v: "indica", label: "Indica", n: counts.indica },
      { v: "hybrid", label: "Hybrid", n: counts.hybrid },
      { v: "sativa", label: "Sativa", n: counts.sativa },
    ];
    $("typeChips").innerHTML = defs.map(function (d) {
      return '<button class="chip" data-type="' + d.v + '" aria-pressed="' + (state.type === d.v) +
        '">' + d.label + ' <span class="n">' + d.n + "</span></button>";
    }).join("");
    var quick = [
      { k: "onSale", label: "On sale", n: state.data.filter(function (i) { return !!i.original_price; }).length },
      { k: "inStock", label: "In stock", n: state.data.filter(function (i) { return i.in_stock; }).length },
      { k: "isNew", label: "New this week", n: state.data.filter(function (i) { return i.is_new; }).length },
    ];
    $("quickChips").innerHTML = quick.map(function (d) {
      return '<button class="chip" data-quick="' + d.k + '" aria-pressed="' + state[d.k] + '">' +
        d.label + ' <span class="n">' + d.n + "</span></button>";
    }).join("");
  }

  function buildBrands() {
    var brands = {};
    state.data.forEach(function (i) { if (i.brand) brands[i.brand] = (brands[i.brand] || 0) + 1; });
    var names = Object.keys(brands).sort();
    $("brand").innerHTML = '<option value="">All brands (' + names.length + ")</option>" +
      names.map(function (b) {
        return '<option value="' + esc(b) + '"' + (state.brand === b ? " selected" : "") + ">" +
          esc(b) + " (" + brands[b] + ")</option>";
      }).join("");
  }

  function buildAll() {
    buildBrands();
    buildClassChips();
    buildEffectChips();
    buildTypeChips();
  }

  /* ---------- detail sheet ---------- */

  function effectBars(item) {
    var e = effectsOf(item);
    if (!e) return "";
    var rows = EFFECTS.map(function (pair) {
      var v = Math.max(0, Math.min(100, Math.round(Number(e[pair[0]] || 0))));
      return '<div class="effrow"><span class="effname">' + pair[1] + "</span>" +
        '<span class="effbar"><span style="width:' + v + '%"></span></span>' +
        '<span class="effval">' + v + "</span></div>";
    }).join("");
    return '<div class="effbox"><div class="efftitle">Effect rating</div>' + rows +
      (item.effect_note ? '<p class="effnote">' + esc(item.effect_note) + "</p>" : "") +
      '<p class="effnote muted">Rating built from strain type, strain name, THC, CBD and total terpenes on this menu. It is a guide, not a lab test.</p>' +
      "</div>";
  }

  function openModal(id) {
    var item = state.data.find(function (i) { return i.id === id; });
    if (!item) return;
    var stem = imageFor(item);
    var fallback = item.image_url && item.image_url !== stem ? item.image_url : "";
    var hero = stem
      ? '<img src="' + esc(stem) + '"' + (fallback ? ' data-fallback="' + esc(fallback) + '"' : "") +
        ' alt="' + esc(item.strain) + '">'
      : noPhotoHTML(item.strain);

    var badges = (item.badges || []).map(function (b) {
      var cls = /staff/i.test(b) ? "staff" : /new/i.test(b) ? "new" : "deal";
      return '<span class="badge ' + cls + '">' + esc(b) + "</span>";
    }).join(" ");

    var stats = [
      ["Type", klassOf(item)],
      ["THC", item.thc_percent != null ? Number(item.thc_percent).toFixed(1) + "%"
        : item.thc_mg != null ? Number(item.thc_mg).toFixed(1).replace(/\.0$/, "") + " mg" : "—"],
      ["Total terpenes", item.terpenes_percent != null ? Number(item.terpenes_percent).toFixed(2) + "%" : "—"],
      ["CBD", item.cbd_percent != null && item.cbd_percent > 0 ? Number(item.cbd_percent).toFixed(1) + "%"
        : item.cbd_mg != null ? Number(item.cbd_mg).toFixed(1).replace(/\.0$/, "") + " mg" : "—"],
      ["Weight", item.weight_g != null ? grams(item.weight_g) : "—"],
      ["Price per gram", perG(item.price_per_gram) || "—"],
      ["Strain type", item.strain_type || "—"],
      ["Stock", item.in_stock ? (item.quantity ? item.quantity + " available" : "In stock") : "Sold out"],
    ].map(function (s) {
      return '<div class="stat"><div class="k">' + s[0] + '</div><div class="v">' + esc(s[1]) + "</div></div>";
    }).join("");

    var options = (item.options || []).length > 1
      ? '<div class="optionlist">' + item.options.map(function (o) {
          return '<div class="optionrow' + (o.in_stock ? "" : " oos") + '"><span class="o">' +
            esc(o.option || grams(o.weight_g)) + '</span><span class="p">' +
            esc(money(o.sale_price)) + (o.original_price ? ' <small><s>' + money(o.original_price) + "</s></small>" : "") +
            (o.in_stock ? "" : " <small>sold out</small>") + "</span></div>";
        }).join("") + "</div>"
      : "";

    var caption = item.photo_kind === "reference"
      ? '<p class="caption">' + esc(item.photo_caption || "reference photo of this strain — not this exact batch") +
        ' · <a href="' + esc(item.photo_source_url || "#") + '" target="_blank" rel="noopener noreferrer">source</a>' +
        (item.photo_license ? " · " + esc(item.photo_license) : "") +
        (item.photo_credit ? " · photo: " + esc(item.photo_credit) : "") + "</p>"
      : item.photo_kind === "store"
        ? '<p class="caption">Photo from the store menu listing.</p>'
        : '<p class="caption">No photo for this product. We did not find a real photograph we could use, so there is no picture rather than a fake one.</p>';

    var deal = item.deal_text
      ? '<div class="dealbox"><b>Deal</b>' + esc(item.deal_text) + "</div>"
      : badges
        ? '<div class="dealbox"><b>Badges</b>' + badges + "</div>"
        : "";

    var score = matchScore(item);
    var matchBox = score != null
      ? '<div class="dealbox matchbox"><b>Your effect picks</b>' + score + "% match for " +
        esc(state.effects.map(labelOfEffect).join(" + ").toLowerCase()) + "</div>"
      : "";

    $("modalBody").innerHTML =
      '<div class="hero">' + hero + "</div>" +
      '<div class="modal-inner">' +
      '<div class="modal-brand">' + esc(item.brand || "Unknown brand") + "</div>" +
      '<h2 class="modal-title" id="modalTitle">' + esc(item.strain) + "</h2>" +
      '<div class="meta">' +
        '<span class="tag klass">' + esc(klassOf(item)) + "</span>" +
        (item.strain_type ? '<span class="tag ' + typeClass(item.strain_type) + '">' + esc(item.strain_type) + "</span>" : "") +
        (item.subcategory ? '<span class="tag">' + esc(item.subcategory) + "</span>" : "") +
        (item.is_new ? '<span class="tag newtag">New this week</span>' : "") +
      "</div>" +
      '<div class="modal-price"><span class="price">' + money(item.price) + "</span>" +
        (item.original_price ? '<span class="was">' + money(item.original_price) + "</span>" : "") +
        (item.discount_pct ? '<span class="badge deal">' + item.discount_pct + "% off</span>" : "") +
      "</div>" +
      (potencyLine(item) ? '<div class="modal-sub">' + esc(potencyLine(item)) + "</div>" : "") +
      '<div class="modal-sub">Shelf price. Taxes are added at checkout: 10% Ohio excise + 8% sales tax.</div>' +
      (badges && item.deal_text ? '<div style="margin-top:10px">' + badges + "</div>" : "") +
      matchBox +
      '<div class="stats">' + stats + "</div>" +
      deal +
      effectBars(item) +
      options +
      '<a class="cta" href="' + esc(item.product_url) + '" target="_blank" rel="noopener noreferrer">Open at CERTIFIED Cleveland ↗</a>' +
      caption +
      "</div>";

    $("modal").hidden = false;
    document.body.style.overflow = "hidden";
  }

  function closeModal() {
    $("modal").hidden = true;
    document.body.style.overflow = "";
  }

  function debounce(fn, ms) {
    var t;
    return function () {
      clearTimeout(t);
      var args = arguments;
      t = setTimeout(function () { fn.apply(null, args); }, ms);
    };
  }

  /* ---------- wiring ---------- */

  function wire() {
    $("search").addEventListener("input", debounce(function (e) {
      state.q = e.target.value.trim().toLowerCase();
      $("clearSearch").hidden = !state.q;
      render();
    }, 90));
    $("clearSearch").addEventListener("click", function () {
      $("search").value = "";
      state.q = "";
      $("clearSearch").hidden = true;
      render();
      $("search").focus();
    });
    $("classChips").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-class]");
      if (!btn) return;
      state.klass = btn.getAttribute("data-class");
      $("classChips").querySelectorAll(".chip").forEach(function (c) {
        c.setAttribute("aria-pressed", String(c.getAttribute("data-class") === state.klass));
      });
      render();
    });
    $("effectChips").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-effect]");
      if (!btn) return;
      var key = btn.getAttribute("data-effect");
      var at = state.effects.indexOf(key);
      if (at > -1) state.effects.splice(at, 1);
      else state.effects.push(key);
      btn.setAttribute("aria-pressed", String(at === -1));
      if (state.effects.length) {
        state.sort = "match";
        $("sort").value = "match";
      }
      render();
    });
    $("clearEffects").addEventListener("click", function () {
      state.effects = [];
      $("effectChips").querySelectorAll(".chip").forEach(function (c) { c.setAttribute("aria-pressed", "false"); });
      render();
    });
    $("typeChips").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-type]");
      if (!btn) return;
      state.type = btn.getAttribute("data-type");
      $("typeChips").querySelectorAll(".chip").forEach(function (c) {
        c.setAttribute("aria-pressed", String(c.getAttribute("data-type") === state.type));
      });
      render();
    });
    $("quickChips").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-quick]");
      if (!btn) return;
      var key = btn.getAttribute("data-quick");
      state[key] = !state[key];
      btn.setAttribute("aria-pressed", String(state[key]));
      render();
    });
    $("sort").addEventListener("change", function (e) {
      state.sort = e.target.value;
      render();
    });
    $("filtersBtn").addEventListener("click", function () {
      var open = $("filtersPanel").hidden;
      $("filtersPanel").hidden = !open;
      $("filtersBtn").setAttribute("aria-expanded", String(open));
    });
    $("brand").addEventListener("change", function (e) { state.brand = e.target.value; render(); });
    $("weight").addEventListener("change", function (e) { state.weight = e.target.value; render(); });
    var priceInputs = function () {
      state.min = $("minPrice").value === "" ? null : Number($("minPrice").value);
      state.max = $("maxPrice").value === "" ? null : Number($("maxPrice").value);
      render();
    };
    $("minPrice").addEventListener("input", debounce(priceInputs, 200));
    $("maxPrice").addEventListener("input", debounce(priceInputs, 200));

    function resetAll() {
      state.q = ""; state.klass = ""; state.type = ""; state.brand = ""; state.weight = ""; state.deal = null;
      state.effects = [];
      renderDeals();
      state.min = null; state.max = null; state.inStock = false; state.onSale = false; state.isNew = false;
      state.sort = "match"; $("sort").value = "match";
      $("search").value = ""; $("clearSearch").hidden = true;
      $("brand").value = ""; $("weight").value = ""; $("minPrice").value = ""; $("maxPrice").value = "";
      document.querySelectorAll(".chip").forEach(function (c) {
        var isAll = c.hasAttribute("data-type") || c.hasAttribute("data-class");
        c.setAttribute("aria-pressed", String(isAll && c.getAttribute("data-type") === "" || isAll && c.getAttribute("data-class") === ""));
      });
      render();
    }
    $("deals").addEventListener("click", function (e) {
      var card = e.target.closest("[data-deal]");
      if (!card) return;
      var deals = (state.meta && state.meta.deals) || [];
      var deal = deals[Number(card.getAttribute("data-deal"))];
      if (!deal) return;
      state.deal = state.deal === deal.label ? null : deal.label;
      renderDeals();
      render();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
    $("clearDeal").addEventListener("click", function () {
      state.deal = null;
      renderDeals();
      render();
    });
    $("resetFilters").addEventListener("click", resetAll);
    $("emptyReset").addEventListener("click", resetAll);
    $("infoBtn").addEventListener("click", function () {
      var m = state.meta || {};
      alert(
        "Menu checked " + (m.snapshot_label || "") + ".\n\n" +
        "Adult-use menu at CERTIFIED Cleveland, " + ((m.store && m.store.address) || "") + "\n\n" +
        "Prices are shelf prices. Ohio adds 10% excise plus 8% sales tax at checkout.\n\n" +
        "Effect ratings come from strain type, strain name, THC, CBD and total terpenes on this menu — a guide, not a lab test.\n\n" +
        "Photos: store menu photos where the store has them. Where it does not, a real reference photo of the same named strain (credit in the caption). If neither exists, the tile says \"no photo\"."
      );
    });
    grid.addEventListener("click", function (e) {
      var card = e.target.closest(".card");
      if (card) openModal(card.getAttribute("data-id"));
    });
    $("modalClose").addEventListener("click", closeModal);
    $("modal").addEventListener("click", function (e) {
      if (e.target === $("modal")) closeModal();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeModal();
    });
    document.addEventListener("error", function (e) {
      var t = e.target;
      if (t && t.tagName === "IMG" && t.getAttribute("data-fallback")) {
        var next = t.getAttribute("data-fallback");
        t.removeAttribute("data-fallback");
        t.src = next;
      }
    }, true);
  }

  function paintMeta() {
    var m = state.meta || {};
    $("snapshot").textContent = "Menu checked " + (m.snapshot_label || "") + " — prices change daily";
    var tax = m.taxes || {};
    var salesPct = Math.round((tax.sales_rate || 0.08) * 100);
    var excisePct = Math.round((tax.excise_rate || 0.1) * 100);
    $("taxnote").textContent =
      "Shelf prices only. Ohio adds " + excisePct + "% excise + " + salesPct + "% sales tax at checkout.";
    $("footmeta").textContent =
      "Snapshot " + (m.snapshot_label || "") + " · " + (m.product_count || state.data.length) + " products · " +
      (m.store_photo_count || 0) + " store photos · " + (m.reference_photo_count || 0) +
      " reference photos · " + (m.no_photo_count || 0) + " with no photo" +
      (state.live ? " · live data from GitHub" : " · bundled data") +
      ". Source: CERTIFIED Cleveland storefront menu (Dutchie).";
  }

  function applyPayload(payload, live) {
    state.data = payload.strains || [];
    state.meta = payload.meta || {};
    state.live = !!live;
    paintMeta();
    buildAll();
    renderDeals();
    render();
  }

  function fetchJSON(url, ms) {
    return new Promise(function (resolve, reject) {
      var done = false;
      var ctrl = window.AbortController ? new AbortController() : null;
      var timer = setTimeout(function () {
        if (done) return;
        done = true;
        if (ctrl) ctrl.abort();
        reject(new Error("timeout"));
      }, ms);
      fetch(url, { cache: "no-store", signal: ctrl ? ctrl.signal : undefined })
        .then(function (r) {
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.json();
        })
        .then(function (j) {
          if (done) return;
          done = true;
          clearTimeout(timer);
          resolve(j);
        })
        .catch(function (err) {
          if (done) return;
          done = true;
          clearTimeout(timer);
          reject(err);
        });
    });
  }

  function stampOf(payload) {
    var m = (payload && payload.meta) || {};
    return Date.parse(m.snapshot_utc || "") || 0;
  }

  /* Always boot from the bundled snapshot (works offline), then quietly swap in
     the newest GitHub copy if the daily job has run since this build. */
  fetchJSON(LOCAL_DATA, 8000)
    .then(function (payload) {
      if (!(payload.strains || []).length) throw new Error("empty menu data");
      applyPayload(payload, false);
      wire();
      $("sort").value = state.sort;
      fetchJSON(REMOTE_DATA + "?t=" + Date.now(), 9000)
        .then(function (remote) {
          if (!(remote.strains || []).length) return;
          if (stampOf(remote) <= stampOf(payload)) return;
          applyPayload(remote, true);
          $("sort").value = state.sort;
        })
        .catch(function () { /* bundled data stays */ });
    })
    .catch(function (err) {
      $("count").textContent = "Could not load the menu data (" + err.message + ").";
      $("snapshot").textContent = "No snapshot yet";
    });
})();
