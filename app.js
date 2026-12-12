"use strict";
const byId = id => document.getElementById(id);
const adminKey = () => byId("adminKey").value.trim();
const labels = {
  dashboard:"داشبورد",backend_api:"رابط برنامه‌نویسی",consent_storage:"ذخیره رضایت",bale_bot:"ربات بله",
  admin_security:"امنیت پنل",fal_ai:"سرویس مدل‌های رسانه‌ای",group_games:"بازی‌های گروهی",
  group_moderation:"مدیریت گروه",group_xp_ranking:"امتیاز و رتبه‌بندی",channel_post_review:"بررسی پست کانال",
  channel_comments:"پاسخ به دیدگاه‌ها",audio_engine:"موتور پردازش صدا",avatar_engine:"موتور تصویر",
  lip_sync:"هماهنگی لب",bale_live_call:"تماس زنده بله"
};
const states = {
  ready:["آماده در برنامه","good"],configured:["کلید تنظیم شده","good"],
  configured_waiting_for_webhook_test:["تنظیم شده؛ آزمون میدانی لازم است","warn"],
  not_configured_missing_bot_token_and_webhook_secret:["توکن یا راز وب‌هوک تنظیم نشده","off"],
  locked_until_admin_api_key_is_set:["قفل؛ کلید مدیریت تنظیم نشده","off"],
  key_present_model_not_selected_or_verified:["کلید موجود؛ مدل تأیید نشده","warn"],
  not_configured_optional:["تنظیم نشده (اختیاری)","off"],
  tic_tac_toe_rps_and_24_group_activities_with_quiz_riddle_scores:["دوز، RPS و ۲۴ فعالیت گروهی","good"],
  group_rules_and_allowlisted_settings_only_no_member_restrictions:["قوانین و تنظیمات مجاز؛ بدون محدودسازی عضو","warn"],
  quiz_xp_points_and_chat_leaderboard_ready:["امتیاز، XP و رتبه‌بندی گفتگو","good"],
  planned_not_implemented:["برنامه‌ریزی‌شده؛ هنوز پیاده‌سازی نشده","off"],
  interface_only_no_model:["فقط رابط؛ موتور متصل نیست","warn"],
  synthetic_farsi_tts_requires_fal_key:["تبدیل متن فارسی به گفتار؛ نیازمند کلید سرویس","warn"],
  opt_in_voice_analysis_vocal_cleanup_original_instrumental_and_mp3_mix_requires_fal_key:["ساخت آهنگ از ویس؛ نیازمند کلید سرویس و رضایت کاربر","warn"],
  not_implemented:["پیاده‌سازی نشده","off"],
  unverified_not_connected:["متصل یا تأیید نشده","off"]
};
async function request(path, options={}) {
  const headers = new Headers(options.headers || {});
  headers.set("X-Admin-Key", adminKey());
  let response;
  try { response = await fetch(path, {...options, headers, cache:"no-store"}); }
  catch { throw new Error("ارتباط با سرور برقرار نشد؛ اتصال اینترنت یا نشانی میزبان را بررسی کن."); }
  let data = {};
  try { data = await response.json(); } catch {}
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "";
    if (response.status === 401) throw new Error("کلید مدیریت معتبر نیست.");
    if (response.status === 503) throw new Error(detail || "این قابلیت روی میزبان پیکربندی نشده است.");
    throw new Error(detail || "درخواست ناموفق بود (" + response.status + ").");
  }
  return data;
}
function setBusy(button, busy, busyText="در حال انجام…") {
  if (!button.dataset.label) button.dataset.label = button.textContent;
  button.disabled = busy;
  button.textContent = busy ? busyText : button.dataset.label;
}
function showMessage(id, message, kind="info") {
  const node=byId(id); node.textContent=message; node.dataset.kind=kind;
}
function renderState(value) {
  const [label,kind]=states[value] || [String(value).replaceAll("_"," "), "warn"];
  return {label,kind};
}
async function loadHealth() {
  const light=byId("healthLight"), title=byId("healthTitle"), detail=byId("healthDetail"), summary=byId("apiSummary");
  try {
    const data=await request("/health");
    if (data.ok) {
      title.textContent="سرویس پاسخ می‌دهد";
      detail.textContent="نسخه " + (data.version || "نامشخص") + " · سلامت API";
      summary.textContent="پاسخ‌گو";
      light.style.background="var(--green)";
    } else throw new Error("پاسخ سلامت نامعتبر است.");
  } catch(error) {
    title.textContent="سرویس در دسترس نیست";
    detail.textContent=error.message;
    summary.textContent="خطا";
    light.style.background="var(--red)";
  }
}
async function loadCaps() {
  const box=byId("caps"); box.replaceChildren();
  const loading=document.createElement("p"); loading.className="muted"; loading.textContent="در حال دریافت وضعیت…"; box.append(loading);
  try {
    const data=await request("/api/capabilities");
    box.replaceChildren();
    for (const [key,value] of Object.entries(data)) {
      const row=document.createElement("div"); row.className="cap-row";
      const name=document.createElement("span"); name.textContent=labels[key] || key;
      const status=document.createElement("span"); const state=renderState(value);
      status.textContent=state.label; status.className="state-"+state.kind;
      row.append(name,status); box.append(row);
    }
    byId("baleSummary").textContent=renderState(data.bale_bot || "not_configured_missing_bot_token_and_webhook_secret").label;
    byId("lastUpdated").textContent="آخرین بررسی: "+new Intl.DateTimeFormat("fa-IR",{hour:"2-digit",minute:"2-digit"}).format(new Date());
  } catch(error) {
    box.replaceChildren(); const message=document.createElement("p"); message.className="muted"; message.textContent=error.message; box.append(message);
    byId("baleSummary").textContent="وضعیت نامشخص";
  }
}
async function refreshAll() { await Promise.all([loadHealth(),loadCaps()]); }
byId("refresh").addEventListener("click",refreshAll);
byId("refreshCaps").addEventListener("click",loadCaps);

byId("loadConsent").addEventListener("click",async event=>{
  const button=event.currentTarget, user=byId("user").value.trim();
  if(!/^[a-zA-Z0-9._-]{3,100}$/.test(user)){showMessage("msg","شناسه باید ۳ تا ۱۰۰ نویسه و فقط شامل حروف انگلیسی، عدد، نقطه، خط تیره یا زیرخط باشد.","error");return;}
  setBusy(button,true);
  try {
    const data=await request("/api/consent/"+encodeURIComponent(user));
    byId("audio").checked=Boolean(data.audio_processing);
    byId("avatar").checked=Boolean(data.avatar_processing);
    showMessage("msg","تنظیمات ذخیره‌شده بارگذاری شد.");
  } catch(error){showMessage("msg",error.message,"error");}
  finally{setBusy(button,false);}
});
byId("save").addEventListener("click",async event=>{
  const button=event.currentTarget,user=byId("user").value.trim();
  if(!/^[a-zA-Z0-9._-]{3,100}$/.test(user)){showMessage("msg","شناسهٔ محلی معتبر وارد کن (۳ تا ۱۰۰ نویسه، بدون فاصله).","error");return;}
  setBusy(button,true);
  try{
    await request("/api/consent",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({user_key:user,audio_processing:byId("audio").checked,avatar_processing:byId("avatar").checked})});
    showMessage("msg","ترجیحات با موفقیت ذخیره شد.");
  }catch(error){showMessage("msg",error.message,"error");}
  finally{setBusy(button,false);}
});
byId("revoke").addEventListener("click",async event=>{
  const button=event.currentTarget,user=byId("user").value.trim();
  if(!/^[a-zA-Z0-9._-]{3,100}$/.test(user)){showMessage("msg","ابتدا شناسهٔ محلی معتبر وارد کن.","error");return;}
  if(!window.confirm("رضایت‌های ذخیره‌شده برای این شناسه حذف شوند؟")) return;
  setBusy(button,true);
  try{
    await request("/api/consent/"+encodeURIComponent(user),{method:"DELETE"});
    byId("audio").checked=false;byId("avatar").checked=false;
    showMessage("msg","رضایت‌های ذخیره‌شده حذف شدند.");
  }catch(error){showMessage("msg",error.message,"error");}
  finally{setBusy(button,false);}
});
async function adminAction(path,button) {
  setBusy(button,true);
  try {
    const data=await request(path,{method:"POST"});
    if(data.bot) showMessage("botMsg","توکن پذیرفته شد؛ ربات: "+(data.bot.first_name||data.bot.username||"تأیید شد")+". این نتیجه به‌تنهایی دریافت پیام در گروه را ثابت نمی‌کند.");
    else showMessage("botMsg","درخواست ثبت وب‌هوک پذیرفته شد. برای تأیید نهایی، در بله دستور /شروع را آزمایش کن.");
    await loadCaps();
  } catch(error){showMessage("botMsg",error.message,"error");}
  finally{setBusy(button,false);}
}
byId("verifyBot").addEventListener("click",event=>adminAction("/api/admin/bale/verify",event.currentTarget));
byId("setWebhook").addEventListener("click",event=>adminAction("/api/admin/bale/set-webhook",event.currentTarget));

byId("diagnosticsButton").addEventListener("click",async event=>{
  const button=event.currentTarget,out=byId("diagnosticsResult");
  setBusy(button,true);out.replaceChildren();
  const loading=document.createElement("span");loading.className="muted";loading.textContent="در حال بررسی تنظیمات…";out.append(loading);
  try{
    const data=await request("/api/admin/diagnostics");
    const names={database:"پایگاه داده",bale_token_present:"توکن ربات بله",webhook_secret_present:"راز وب‌هوک",webhook_url_https:"نشانی HTTPS وب‌هوک",admin_key_present:"کلید مدیریت",admin_key_strength_ok:"قدرت کلید مدیریت (حداقل ۳۲ نویسه)",fal_key_present:"کلید سرویس مدل",live_call_integration:"اتصال تماس زنده"};
    out.replaceChildren();
    for(const [key,value] of Object.entries(data)){
      const row=document.createElement("div");row.className="diagnostic-row";
      const name=document.createElement("strong");name.textContent=names[key]||key;
      const result=document.createElement("span");
      if(value===true){result.textContent="تنظیم شده";result.className="state-good";}
      else if(value===false){result.textContent="تنظیم نشده";result.className="state-warn";}
      else if(value==="ok"){result.textContent="سالم";result.className="state-good";}
      else if(value==="error"){result.textContent="خطا";result.className="state-off";}
      else {result.textContent=String(value);result.className="state-warn";}
      row.append(name,result);out.append(row);
    }
  }catch(error){out.replaceChildren();const message=document.createElement("span");message.className="state-off";message.textContent=error.message;out.append(message);}
  finally{setBusy(button,false);}
});

const commandGrid=byId("commandGrid");
if(commandGrid){
  const search=byId("commandSearch");
  search.addEventListener("input",()=>{
    const query=search.value.trim().toLocaleLowerCase();
    let visible=0;
    for(const item of commandGrid.querySelectorAll(".command-item")){
      const haystack=(item.dataset.search+" "+item.dataset.command+" "+item.textContent).toLocaleLowerCase();
      const match=haystack.includes(query);
      item.hidden=!match;
      if(match) visible++;
    }
    showMessage("commandFeedback",visible ? visible+" فرمان پیدا شد؛ برای کپی لمس کن." : "فرمانی با این عبارت پیدا نشد.","info");
  });
  commandGrid.addEventListener("click",async event=>{
    const button=event.target.closest(".command-item");
    if(!button) return;
    const command=button.dataset.command;
    try{
      if(navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(command);
      else {
        const helper=document.createElement("textarea");
        helper.value=command;helper.setAttribute("readonly","");helper.style.position="fixed";helper.style.opacity="0";
        document.body.append(helper);helper.select();
        const copied=document.execCommand("copy");helper.remove();
        if(!copied) throw new Error("clipboard_unavailable");
      }
      showMessage("commandFeedback","فرمان "+command+" کپی شد؛ آن را در بله جای‌گذاری کن.","success");
    }catch{
      showMessage("commandFeedback","کپی خودکار در این مرورگر در دسترس نیست؛ فرمان را از روی کارت بخوان: "+command,"error");
    }
  });
}


const ttsButton=byId("generateTTS");
if(ttsButton){
  const stability=byId("ttsStability");
  const stabilityValue=byId("ttsStabilityValue");
  const resultBox=byId("ttsResult");
  stability.addEventListener("input",()=>{stabilityValue.textContent=Number(stability.value).toLocaleString("fa-IR",{maximumFractionDigits:2});});
  ttsButton.addEventListener("click",async()=>{
    const text=byId("ttsText").value.trim();
    if(!text){showMessage("ttsMessage","ابتدا متن فارسی را وارد کن.","error");return;}
    setBusy(ttsButton,true,"در حال ساخت صدا…");
    resultBox.hidden=true;resultBox.replaceChildren();
    try{
      const data=await request("/api/audio/tts",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text,voice:byId("ttsVoice").value,stability:Number(stability.value)})});
      const audio=document.createElement("audio");audio.controls=true;audio.preload="none";audio.src=data.audio_url;
      const link=document.createElement("a");link.href=data.audio_url;link.target="_blank";link.rel="noopener noreferrer";link.textContent="باز کردن فایل صوتی";
      resultBox.append(audio,link);resultBox.hidden=false;
      showMessage("ttsMessage","فایل صوتی ساخته شد. پخش را برای شنیدن انتخاب کن.","success");
    }catch(error){showMessage("ttsMessage",error.message,"error");}
    finally{setBusy(ttsButton,false);}
  });
}

refreshAll();
