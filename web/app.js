const $ = (id) => document.getElementById(id);
let revision = null;
let token = sessionStorage.getItem("twiggy-token"),
  busy = false,
  activeOrder = null,
  profile = null;
async function api(path, options = {}) {
  const r = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: "Bearer " + token } : {}),
      ...options.headers,
    },
  });
  if (!r.ok) {
    let d = await r.json().catch(() => ({}));
    throw Error(
      typeof d.detail === "string" ? d.detail : "Please check your details.",
    );
  }
  return r.json();
}
function bubble(text, kind) {
  $("welcome")?.remove();
  const d = document.createElement("div");
  d.className = "bubble " + kind;
  d.textContent = text;
  $("messages").append(d);
  scroll();
}
function scroll() {
  $("messages").scrollTop = $("messages").scrollHeight;
}
function trace(text, failed = false) {
  const d = document.createElement("div");
  d.className = "trace" + (failed ? " failed" : "");
  d.textContent = text;
  $("messages").append(d);
  scroll();
}
function cart(c) {
  $("total").textContent = "₹" + c.total;
  $("count").textContent = c.items.reduce((n, x) => n + x.quantity, 0);
  $("checkout").disabled = !c.items.length || busy;
  const b = $("cartBody");
  b.replaceChildren();
  if (!c.items.length) {
    const d = document.createElement("div");
    d.className = "empty";
    d.innerHTML =
      '<div class="empty-icon">🛍</div><h3>Your cart is empty</h3><p>Ask Genie to find your next meal.</p>';
    b.append(d);
    return;
  }
  for (const x of c.items) {
    const d = document.createElement("div");
    d.className = "cart-item";
    const title = document.createElement("strong");
    title.textContent = x.name;
    const rest = document.createElement("small");
    rest.textContent = x.restaurant_name + " · " + x.delivery_eta + " min";
    const row = document.createElement("div");
    row.className = "row";
    const q = document.createElement("span");
    q.className = "tag";
    q.textContent = x.quantity + " × ₹" + x.price;
    const price = document.createElement("b");
    price.textContent = "₹" + x.line_total;
    row.append(q, price);
    d.append(title, rest, row);
    const remove = document.createElement("button");
    remove.className = "remove";
    remove.textContent = "Remove";
    remove.onclick = () => send("remove " + x.id);
    d.append(remove);
    b.append(d);
  }
}
async function events(url, options, handle) {
  const r = await fetch(url, {
    ...options,
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
    },
  });
  if (!r.ok) throw Error("Request failed (" + r.status + ")");
  const reader = r.body.getReader(),
    dec = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += dec.decode(value, { stream: true });
    let parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const p of parts) {
      if (p.startsWith("data: ")) handle(JSON.parse(p.slice(6)));
    }
  }
}
async function orderStatus(order) {
  activeOrder = order.order_id;
  $("track").className = "tracking";
  $("track").textContent = "Order · " + order.status.replaceAll("_", " ");
  if (["DELIVERED", "CANCELLED"].includes(order.status)) return;
  try {
    await events("/api/orders/" + order.order_id + "/events", {}, (o) => {
      if (activeOrder !== o.order_id) return;
      $("track").textContent = "Order · " + o.status.replaceAll("_", " ");
      if (o.status !== "PLACED")
        bubble("Order update: " + o.status.replaceAll("_", " "), "genie");
    });
  } catch {}
}
let pendingPrompt = "";
async function send(message) {
  message = message.trim();
  if (!message || busy) return;
  if (!token) {
    pendingPrompt = message;
    openProfile();
    return;
  }
  document.querySelectorAll(".decision").forEach((node) => node.remove());
  busy = true;
  $("input").value = "";
  $("send").disabled = true;
  $("checkout").disabled = true;
  bubble(message, "user");
  try {
    await events(
      "/api/chat",
      { method: "POST", body: JSON.stringify({ text: message, revision }) },
      (e) => {
        if (e.type === "tool") trace("Calling " + e.name + "…");
        if (e.type === "tool_result")
          trace((e.ok ? "✓ " : "✕ ") + e.name, !e.ok);
        if (e.type === "comparison") compareMeals(e.choices);
        if (e.type === "receipt") {
          stopGroup();
          explain(e);
        }
        if (e.type === "message") {
          revision = e.revision || null;
          bubble(e.text, "genie");
          if (
            e.action === "preview" ||
            (e.action === "high_value_confirmation" &&
              e.text.includes("once more")) ||
            (e.text.includes("instead?") && e.action === "refusal")
          ) {
            const bar = document.createElement("div");
            bar.className = "decision";
            for (const [title, value] of [
              [
                e.action === "refusal"
                  ? "Preview this option"
                  : e.action === "preview"
                    ? "Yes, place order"
                    : "Yes, confirm total",
                "yes",
              ],
              ["No thanks", "no"],
            ]) {
              const button = document.createElement("button");
              button.textContent = title;
              button.onclick = () => send(value);
              bar.append(button);
            }
            $("messages").append(bar);
            scroll();
          }
          if ($("voice").dataset.speak === "yes" && "speechSynthesis" in window)
            speechSynthesis.speak(new SpeechSynthesisUtterance(e.text));
        }
        if (e.type === "cart") cart(e.cart);
        if (e.type === "order") orderStatus(e.order);
      },
    );
  } catch (e) {
    bubble(e.message, "genie");
  } finally {
    busy = false;
    $("send").disabled = false;
    try {
      cart(await api("/api/cart"));
    } catch {}
  }
}
function readProfile() {
  return {
    city: $("cityInput").value,
    diet: $("diet").value,
    allergens: $("allergens")
      .value.split(",")
      .map((x) => x.trim())
      .filter(Boolean),
    budget: Number($("budget").value),
    address: $("address").value,
    lat: $("lat").value === "" ? null : Number($("lat").value),
    lng: $("lng").value === "" ? null : Number($("lng").value),
  };
}
function openProfile() {
  $("profileWarning").hidden = !token;
  $("accountError").textContent = "";
  $("modalTitle").textContent = token
    ? "Delivery profile"
    : "Set up your profile";
  $("signup").textContent = token ? "Save profile" : "Create account";
  $("login").hidden = !!token;
  $("demo").hidden = !!token;
  $("logout").hidden = !token;
  $("email").parentElement.hidden = !!token;
  $("password").parentElement.hidden = !!token;
  if (profile) {
    $("cityInput").value = profile.city;
    $("diet").value = profile.diet;
    $("budget").value = profile.budget;
    $("address").value = profile.address;
    $("lat").value = profile.lat ?? "";
    $("lng").value = profile.lng ?? "";
    $("allergens").value = profile.allergens.join(", ");
  }
  $("account").showModal();
}
async function activate() {
  profile = await api("/api/profile");

  $("city").textContent = profile.city + " · " + profile.diet;
  $("accountBtn").textContent = "Account";
  cart(await api("/api/cart"));
}
async function account(mode) {
  try {
    const p = readProfile();
    if (mode !== "login" &&
        ((p.lat === null) !== (p.lng === null) ||
         (p.lat !== null && (!Number.isFinite(p.lat) || Math.abs(p.lat) > 90 || !Number.isFinite(p.lng) || Math.abs(p.lng) > 180)))) {
      throw new Error("Enter both valid coordinates, or clear both.");
    }
    if (token) {
      await api("/api/profile", { method: "PUT", body: JSON.stringify(p) });
    } else {
      let path =
        mode === "demo"
          ? "/api/eval/token"
          : mode === "login"
            ? "/api/login"
            : "/api/signup";
      const body =
        mode === "demo"
          ? p
          : {
              email: $("email").value,
              password: $("password").value,
              ...(mode === "signup" ? { profile: p } : {}),
            };
      const r = await api(path, { method: "POST", body: JSON.stringify(body) });
      token = r.token;
      sessionStorage.setItem("twiggy-token", token);
    }
    await activate();
    document.querySelectorAll(".decision").forEach((n) => n.remove());
    $("account").close();
    if (joinKey) return joinTable();
    if (invitePending) {
      invitePending = false;
      return startGroup();
    }
    if (pendingPrompt) {
      const q = pendingPrompt;
      pendingPrompt = "";
      send(q);
    }
  } catch (e) {
    $("accountError").textContent = e.message;
  }
}
$("send").onclick = () => send($("input").value);
$("input").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    send($("input").value);
  }
};
document
  .querySelectorAll("[data-prompt]")
  .forEach((b) => (b.onclick = () => send(b.dataset.prompt)));
$("geo").onclick = () => {
  if (!navigator.geolocation) {
    $("geoStatus").textContent = "Device location is unavailable. Enter coordinates manually instead.";
    return;
  }
  $("geoStatus").textContent = "Requesting location permission…";
  navigator.geolocation.getCurrentPosition(
    ({coords}) => {
      $("lat").value = coords.latitude.toFixed(5);
      $("lng").value = coords.longitude.toFixed(5);
      $("geoStatus").textContent = "Coordinates captured. Save the profile to use them.";
    },
    () => { $("geoStatus").textContent = "Location unavailable or not granted. City-centre estimates still work."; },
    {timeout: 10000, maximumAge: 0, enableHighAccuracy: false}
  );
};
$("clearGeo").onclick = () => {
  $("lat").value = $("lng").value = "";
  $("geoStatus").textContent = "Coordinates cleared. ETA will use the city centre.";
};
$("profileBtn").onclick = $("accountBtn").onclick = openProfile;
$("checkout").onclick = () => send("review cart");
$("signup").onclick = () => account("signup");
$("login").onclick = () => account("login");
$("demo").onclick = () => account("demo");
$("logout").onclick = async () => {
  try {
    await api("/api/logout", { method: "POST" });
  } catch {}
  sessionStorage.removeItem("twiggy-token");
  location.reload();
};
$("newChat").onclick = async () => {
  if (token) await api("/api/chat/reset", { method: "POST" });
  location.reload();
};
$("voice").onclick = () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) {
    bubble(
      "Voice recognition is not supported in this browser. Please type your request.",
      "genie",
    );
    return;
  }
  const r = new SR();
  r.lang = "en-IN";
  r.onresult = (e) => {
    $("voice").dataset.speak = "yes";
    send(e.results[0][0].transcript);
  };
  r.onerror = () =>
    bubble("Microphone unavailable. Please type instead.", "genie");
  r.start();
};
if (token)
  activate().catch(() => {
    token = null;
    sessionStorage.removeItem("twiggy-token");
  });
let joinKey = new URLSearchParams(location.hash.slice(1)).get("table");
let polling = null,
  invitePending = false;
function node(tag, text, cls = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = cls;
  return el;
}
function compareMeals(choices) {
  const wrap = node("div", "", "decision choices");
  choices.forEach((x, i) => {
    const item = node("button", "");
    item.append(
      node("small", x.label),
      node("strong", x.quantity + " × " + x.name),
      node("span", x.restaurant),
      node("b", "₹" + x.price + " · " + x.eta + " min · ★ " + x.rating),
    );
    item.onclick = () => send("choose " + (i + 1));
    wrap.append(item);
  });
  $("messages").append(wrap);
  scroll();
}
function explain(e) {
  const proof = node("div", "", "proof");
  proof.append(
    node("strong", "Why this fits"),
    node(
      "p",
      "₹" +
        e.remaining +
        " left of ₹" +
        e.limit +
        " · " +
        e.diet +
        (e.excluded.length ? " · Excluded: " + e.excluded.join(", ") : ""),
    ),
  );
  for (const i of e.items)
    proof.append(
      node(
        "small",
        i.restaurant + " · " + i.name + " · Spice " + i.spice + "/5",
      ),
      node(
        "p",
        i.prep +
          " min prep + " +
          i.travel +
          " min travel" +
          (e.eta_limit ? " · " + e.eta_limit + " min limit" : ""),
      ),
    );
  $("messages").append(proof);
}
function stopGroup() {
  clearInterval(polling);
  polling = null;
  $("invite").textContent = "Group order";
}
function showGroup() {
  if (!$("group").open) $("group").showModal();
  return $("groupContent");
}
$("dismissGroup").onclick = () => $("group").close();
async function startGroup() {
  if (!token) {
    invitePending = true;
    openProfile();
    return;
  }
  if (polling) {
    showGroup();
    return;
  }
  const target = showGroup();
  target.replaceChildren(node("p", "Creating invitation…"));
  try {
    const { invite } = await api("/api/group/invite", { method: "POST" });
    document.querySelectorAll(".decision").forEach((el) => el.remove());
    const link = node("input", "");
    link.readOnly = true;
    link.value = location.origin + "/#table=" + invite;
    const copy = node("button", "Copy invite", "primary");
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(link.value);
        copy.textContent = "Copied";
      } catch {
        link.select();
      }
    };
    const end = node("button", "Close group", "secondary");
    end.onclick = async () => {
      await api("/api/group/invite", { method: "DELETE" });
      stopGroup();
      $("group").close();
    };
    target.replaceChildren(
      node(
        "p",
        "Share with friends in " +
          profile.city +
          ". Each guest account can add one portion. Anyone with this link can join. Reviewing the cart closes the link.",
      ),
      link,
      copy,
      end,
    );
    $("invite").textContent = "Manage group";
    const expiry = Date.now() + 900000;
    polling = setInterval(async () => {
      if (Date.now() > expiry) return stopGroup();
      if (!busy)
        try {
          cart(await api("/api/cart"));
        } catch {
          stopGroup();
        }
    }, 3000);
  } catch (e) {
    target.textContent = e.message;
  }
}
$("invite").onclick = startGroup;
async function joinTable() {
  const target = showGroup();
  target.replaceChildren(node("p", "Checking available dishes…"));
  try {
    const { choices } = await api("/api/group/choices", {
      method: "POST",
      body: JSON.stringify({ invite: joinKey }),
    });
    const filter = node("input", "");
    filter.placeholder = "Search dishes or restaurants";
    const list = node("div", "", "guest-list");
    function render() {
      list.replaceChildren();
      for (const x of choices.filter((x) =>
        (x.name + " " + x.restaurant)
          .toLowerCase()
          .includes(filter.value.toLowerCase()),
      )) {
        const btn = node("button", "", "secondary");
        btn.append(
          node("strong", x.name + " · ₹" + x.price),
          node("small", x.restaurant + " · " + x.eta + " min"),
          node(
            "small",
            "Allergens: " + (x.allergens.join(", ") || "none listed"),
          ),
        );
        btn.onclick = async () => {
          btn.disabled = true;
          try {
            await api("/api/group/add", {
              method: "POST",
              body: JSON.stringify({ invite: joinKey, dish_id: x.id }),
            });
            target.replaceChildren(
              node("p", x.name + " added. The host will review the order."),
            );
            joinKey = null;
            history.replaceState(null, "", "/");
          } catch (e) {
            target.textContent = e.message;
          }
        };
        list.append(btn);
      }
      if (!list.childElementCount)
        list.append(node("p", "No matching dishes."));
    }
    filter.oninput = render;
    target.replaceChildren(
      node(
        "p",
        "Choose one portion for the host’s cart. Both profiles apply. Check cross-contact with the restaurant.",
      ),
      filter,
      list,
    );
    render();
  } catch (e) {
    target.textContent = e.message;
  }
}
if (joinKey) {
  if (token) joinTable();
  else openProfile();
}

const hour = Number(
  new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    hourCycle: "h23",
    timeZone: "Asia/Kolkata",
  }).format(new Date()),
);
const meal = document.querySelector(".suggestions button:nth-child(3)");
const [title, subtitle, prompt] =
  hour >= 5 && hour < 11
    ? ["Breakfast", "Idli sambar", "Compare idli under 300"]
    : hour >= 11 && hour < 16
      ? ["Lunch picks", "Paneer dishes", "Compare paneer under 350"]
      : hour >= 16 && hour < 19
        ? ["Evening snack", "Street food", "Compare street food under 250"]
        : ["Dinner for two", "Masala dosa", "Compare masala dosa for two"];
meal.querySelector("strong").textContent = title;
meal.querySelector("small").textContent = subtitle;
meal.dataset.prompt = prompt;
