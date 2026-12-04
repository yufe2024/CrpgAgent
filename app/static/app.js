const $ = (id) => document.getElementById(id);
const storageKey = "silver-leaf-game";
let snapshot = null;
let busy = false;
let failedRequest = null;

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function api(path, body) {
  const response = await fetch(path, body ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
  } : {});
  if (!response.ok) {
    const error = await response.json();
    const message = Array.isArray(error.detail) ? error.detail[0].msg : error.detail;
    throw Object.assign(new Error(message || "请求未完成，请重试。"), {status: response.status});
  }
  return response.json();
}

function feedback(message) {
  $("feedback").textContent = message || "";
  $("feedback").hidden = !message;
}

function setBusy(value) {
  busy = value;
  const complete = snapshot?.game.quest_status === "complete";
  $("send").disabled = value || !snapshot || complete;
  $("action-input").disabled = value || !snapshot || complete;
  $("restart").disabled = value;
  $("play-again").disabled = value;
  document.querySelectorAll("[data-action]").forEach((button) => { button.disabled = value; });
  $("waiting").hidden = !value || !snapshot;
  $("messages").setAttribute("aria-busy", String(value));
  $("save-status").textContent = value ? "行动处理中" : snapshot ? "已自动保存" : "尚未连接";
}

function renderCheck(check) {
  const card = element("div", "check" + (check.success ? "" : " failed"));
  const heading = element("div", "check-heading");
  heading.append(element("span", "die-icon", "20"), element("strong", "", check.skill_name + "检定"),
    element("span", "check-result", check.success ? "成功" : "失败"));
  let dice = `d20 ${check.selected}`;
  if (check.mode !== "normal") {
    dice = `d20 [${check.rolls.join(", ")}] ${check.mode === "advantage" ? "优势取高" : "劣势取低"} ${check.selected}`;
  }
  card.append(heading, element("div", "check-detail",
    `${dice} + ${check.ability_name} ${check.modifier} + 熟练 ${check.proficiency} = ${check.total}，对照 DC ${check.dc}`));
  return card;
}

function renderMessages(messages) {
  const nodes = messages.map((message) => {
    const article = element("article", "message " + message.role);
    article.append(element("div", "message-avatar", message.role === "user" ? "你" : "✦"));
    const body = element("div", "message-body");
    body.append(element("div", "message-name",
      message.role === "user" ? "你的行动" : message.npc_id === "entrance_guard" ? "看守马洛" : "旅途主持"));
    if (message.flavor) body.append(element("p", "flavor", message.flavor));
    body.append(element("p", "", message.content));
    if (message.rule_note) {
      const detail = message.rule_note === message.content ? "未执行" : `未执行 · ${message.rule_note}`;
      body.append(element("p", "check-detail", detail));
    }
    if (message.preparation) {
      const ruling = message.ruling;
      const decision = {approve: "裁定批准", reject: "裁定拒绝", clarify: "需要澄清"}[ruling?.decision];
      body.append(element("p", "", `准备 · ${message.preparation.method}`));
      if (decision) body.append(element("p", "", `${decision} · ${ruling.reason}`));
      if (message.accepted) {
        const effect = message.applied_effect ? "获得优势" : "优势与劣势抵消";
        body.append(element("p", "", `${effect} · 基础 ${message.base_minutes} 分钟 + 准备 ${message.preparation_minutes} 分钟`));
      } else if (!ruling || ruling.decision === "approve") {
        body.append(element("p", "", "规则未允许执行"));
      }
    }
    if (message.check) body.append(renderCheck(message.check));
    if (message.citations?.length) {
      const details = element("details", "");
      details.append(element("summary", "", "依据"));
      const labels = {fact: "记录", rumor: "传闻", opinion: "观点"};
      for (const citation of message.citations) {
        details.append(element("p", "", `${citation.title} · ${labels[citation.kind]} · ${citation.attribution}`));
        details.append(element("p", "", citation.excerpt));
      }
      body.append(details);
    }
    article.append(body);
    return article;
  });
  $("messages").replaceChildren(...nodes);
  $("messages").scrollTop = $("messages").scrollHeight;
}

function render(data) {
  snapshot = data;
  const game = data.game;
  const complete = game.quest_status === "complete";
  $("scene-name").textContent = game.location.name;
  $("scene-eyebrow").textContent = game.location.eyebrow;
  $("scene-description").textContent = game.location.description;
  $("scene-image").src = game.location.image;
  $("scene-image").alt = "场景：" + game.location.name;
  $("journey-time").textContent = `旅程 ${String(Math.floor(game.summary.minutes / 60)).padStart(2, "0")}:${String(game.summary.minutes % 60).padStart(2, "0")}`;
  $("objective").textContent = game.objective;
  $("quest-status").textContent = complete ? "已完成" : "进行中";
  $("step-entry").classList.toggle("done", game.entrance_permission);
  $("step-token").classList.toggle("done", game.inventory.some((item) => item.id === "silver_token"));
  $("step-return").classList.toggle("done", complete);
  $("character-name").textContent = game.character.name;
  $("character-identity").textContent = game.character.identity;
  $("abilities").replaceChildren(...game.character.abilities.map((ability) => {
    const node = element("div", "ability");
    node.append(element("div", "ability-name", ability.name), element("div", "ability-score", ability.score),
      element("div", "ability-modifier", (ability.modifier >= 0 ? "+" : "") + ability.modifier));
    return node;
  }));
  $("skills").textContent = game.character.skills.join(" / ");
  $("item-count").textContent = game.inventory.length + " 件";
  $("inventory").replaceChildren(...game.inventory.map((item) => {
    const node = element("li", item.id === "silver_token" ? "token" : "");
    node.title = item.description;
    node.append(element("span", "item-symbol", item.id === "silver_token" ? "♧" : "◇"), element("span", "", item.name));
    return node;
  }));
  $("known-facts").replaceChildren(...game.known_facts.map((fact) => element("p", "", game.facts[fact])));
  $("map").replaceChildren(...game.map.map((place, index) => {
    const reachable = place.accessible && !complete;
    const node = element(reachable ? "button" : "div", "map-node" + (place.current ? " current" : "") + (reachable ? " reachable" : ""));
    if (place.current) node.setAttribute("aria-current", "location");
    if (reachable) {
      node.type = "button";
      node.dataset.action = "move";
      node.title = "前往" + place.name;
      node.addEventListener("click", () => act({action: {
        action_type: "move", target_id: place.id, utterance: node.title,
      }}));
    }
    node.append(element("span", "node-number", String(index + 1).padStart(2, "0")), element("span", "node-name", place.name),
      element("span", "node-state", place.current ? "你在这里" : reachable ? "可前往 ↗" : ""));
    return node;
  }));
  $("suggestions").replaceChildren(...game.suggestions.map((suggestion) => {
    const node = element("button", "suggestion", suggestion.label);
    node.type = "button";
    node.dataset.action = suggestion.action.action_type;
    node.addEventListener("click", () => act({action: {...suggestion.action, utterance: suggestion.label}}));
    return node;
  }));
  $("action-form").hidden = complete;
  document.querySelector(".composer-foot").hidden = complete;
  $("ending").hidden = !complete;
  $("ending-summary").textContent = `${game.summary.turns} 次行动 · ${game.summary.minutes} 分钟 · ${game.summary.checks} 次检定，${game.summary.successes} 次成功`;
  renderMessages(data.messages);
  feedback(data.warning);
}

async function act(payload) {
  if (busy || !snapshot) return;
  const signature = JSON.stringify(payload);
  const body = failedRequest?.signature === signature ? failedRequest.body : {request_id: crypto.randomUUID(), ...payload};
  setBusy(true);
  feedback(null);
  try {
    const data = await api(`/api/games/${snapshot.game.id}/actions`, body);
    render(data);
    failedRequest = null;
    if (payload.text && data.accepted !== false) $("action-input").value = "";
  } catch (error) {
    failedRequest = {signature, body};
    feedback(error.message === "Failed to fetch" ? "网络连接中断，请重试。输入已保留。" : error.message);
  } finally {
    setBusy(false);
    if (payload.text && snapshot.game.quest_status !== "complete") $("action-input").focus();
  }
}

async function restart() {
  if (busy) return;
  setBusy(true);
  feedback(null);
  try {
    const data = await api("/api/games", {});
    localStorage.setItem(storageKey, data.game.id);
    failedRequest = null;
    $("action-input").value = "";
    render(data);
  } catch (error) {
    feedback(error.message);
  } finally {
    setBusy(false);
  }
}

$("action-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("action-input").value.trim();
  if (text) act({text});
});
$("action-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("action-form").requestSubmit();
  }
});
$("restart").addEventListener("click", restart);
$("play-again").addEventListener("click", restart);

async function boot() {
  setBusy(true);
  try {
    const health = await api("/api/health");
    $("model-label").textContent = health.model;
    const gameId = localStorage.getItem(storageKey);
    let data;
    if (gameId) {
      try {
        data = await api(`/api/games/${gameId}`);
      } catch (error) {
        if (error.status !== 404 && error.status !== 422) throw error;
      }
    }
    data = data || await api("/api/games", {});
    localStorage.setItem(storageKey, data.game.id);
    render(data);
  } catch (error) {
    feedback(error.message);
    $("model-label").textContent = "连接未完成";
  } finally {
    setBusy(false);
  }
}

boot();
