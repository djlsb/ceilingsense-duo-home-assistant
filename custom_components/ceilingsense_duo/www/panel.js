import "./cards.js";

function el(tag,text) {
  const node=document.createElement(tag);
  if(text!==undefined)node.textContent=text;
  return node;
}

class CeilingSensePanel extends HTMLElement {
  constructor() {
    super();this.attachShadow({mode:"open"});
  }
  connectedCallback() {if(this.ha && !this.loading)this.load();}
  set hass(value) {
    this.ha=value;
    if(this.settings)this.settings.hass=value;
    if(this.isConnected && !this.loading)this.load();
  }
  call(op,entry="",data={}) {
    return this.ha.callWS({type:"ceilingsense_duo/control",op,entry,data});
  }
  async load() {
    this.loading=true;
    this.notice=el("output");this.notice.setAttribute("role","status");
    const style=el("style",`
      :host{display:block;height:100%;overflow:auto;box-sizing:border-box;background:var(--primary-background-color);color:var(--primary-text-color)}
      main{max-width:850px;margin:auto;padding:20px clamp(14px,4vw,42px) 60px;font-family:var(--ha-font-family-body,system-ui,sans-serif)}
      h1,h2{line-height:1.12}section{border:1px solid var(--divider-color);border-radius:16px;padding:16px;background:var(--card-background-color);margin:16px 0}
      .row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}button,select,input{font:inherit;max-width:100%;min-height:42px}button{cursor:pointer}
      label{display:grid;gap:5px;margin:.9em 0}a{color:var(--primary-color)}output{display:block;white-space:pre-wrap;padding:.5em 0}
      iframe{height:clamp(520px,75vh,880px);width:100%;border:0}button:focus-visible,a:focus-visible{outline:3px solid var(--primary-color)}`);
    const main=el("main"), top=el("div");top.className="row";
    const menu=el("button","☰");menu.setAttribute("aria-label","Open Home Assistant sidebar");
    menu.onclick=()=>this.dispatchEvent(new CustomEvent("hass-toggle-menu",{bubbles:true,composed:true}));
    top.append(menu,el("h1","CeilingSense Duo"));main.append(top,this.notice);
    this.shadowRoot.replaceChildren(style,main);
    try {
      const units=await this.call("list");
      if(!units.length) {
        const link=el("a","Add a paired sensor");
        link.href="/config/integrations/dashboard/add?domain=ceilingsense_duo";
        main.append(el("p","Pair your sensor with Matter or BTHome in Home Assistant, then add the CeilingSense Duo integration."),link);
        return;
      }
      const select=el("select");select.setAttribute("aria-label","Linked device");
      for(const u of units)select.add(new Option(u.name,u.id));
      const url=new URL(location.href), requested=url.searchParams.get("entry");
      if(units.some(u=>u.id===requested))select.value=requested;
      main.append(select);
      const area=el("div");main.append(area);
      const choose=()=>{
        url.searchParams.set("entry",select.value);
        history.replaceState(history.state,"",url);
        this.notice.textContent="";
        this.showUnit(units.find(u=>u.id===select.value),area);
      };
      select.onchange=choose;choose();
    } catch(error) {this.notice.textContent=error.message||"Could not load linked devices. Refresh the panel to retry.";}
  }
  showUnit(u,area) {
    this.current=u.id;this.settings=null;area.replaceChildren();
    const message=(text)=>{if(this.current===u.id)this.notice.textContent=text;};
    const control=(text,run)=>{
      const b=el("button",text);
      b.onclick=async()=>{
        b.disabled=true;
        try{await run();}catch(e){message(e.message||"The request failed.");}finally{b.disabled=false;}
      };
      return b;
    };
    const section=(title)=>{const s=el("section");s.append(el("h2",title));area.append(s);return s;};
    const label=(caption,field)=>{const l=el("label",caption);l.append(field);return l;};
    const setup=section("Link "+u.name);
    const file=el("input");file.type="file";file.accept=".json,application/json";
    const host=el("input");host.type="text";host.autocomplete="off";host.spellcheck=false;
    const status=el("p",u.mode===3?"Bluetooth profile linked.":u.linked?"IP controls linked.":"Choose the private setup file saved by the USB installer.");
    setup.append(status,label("Sensor setup file",file),label("Local sensor IP address (Wi-Fi or Thread only)",host));
    setup.append(control("Link setup file",async()=>{
      const selected=file.files[0];
      if(!selected || selected.size>65536)throw Error("Choose a sensor setup JSON file smaller than 64 KiB.");
      let profile;
      try{profile=JSON.parse(await selected.text());}catch{throw Error("The selected file is not valid JSON.");}
      const {format,model,mode,key}=profile || {};
      const updated=await this.call("link",u.id,{profile:{format,model,mode,key},host:host.value.trim()});
      file.value="";host.value="";
      if(this.current===u.id){this.showUnit(updated,area);message("Sensor profile linked.");}
    }));
    const dashboard=section("Device dashboard");
    dashboard.append(el("p","Create a dashboard for this sensor. Home Assistant keeps your layout when you return here."));
    const route=el("a","Open dashboard");
    route.href="/"+u.dashboard;route.hidden=true;
    dashboard.append(control("Create or open dashboard",async()=>{
      const ws=(type,extra={})=>this.ha.callWS({type,...extra});
      const existing=(await ws("lovelace/dashboards/list")).some(d=>d.url_path===u.dashboard);
      if(!existing) {
        try {
          await ws("lovelace/dashboards/create",{url_path:u.dashboard,title:u.name,icon:"mdi:radar",show_in_sidebar:true,require_admin:false});
        } catch(error) {
          const after=await ws("lovelace/dashboards/list");
          if(!after.some(d=>d.url_path===u.dashboard)) throw error;
        }
      }
      await this.call("dashboard/seed",u.id);
      route.hidden=false;message("Device dashboard ready.");
    }),document.createTextNode(" "),route);
    if(u.mapped) {
      const map=section("Detection zones");
      const i=el("iframe");i.title="Device detection map and zone editor";
      i.src="/ceilingsense-assets/map.html?radar="+(u.model.toLowerCase().includes("2460")?"ld2460":"ld2450")+"&still="+Number(["pair2450","pair2460","closetPair2450","closetPair2460"].includes(u.model));
      i.onload=()=>{
        if(this.current!==u.id || !i.contentWindow)return;
        i.contentWindow.radarCall=(op,data)=> {
          if(!["zones","zones/change"].includes(op))throw Error("Unsupported map operation.");
          return this.call(op,u.id,data);
        };
      };
      map.append(i);
    }
    this.settings=el("ceilingsense-settings");this.settings.setConfig({entry:u.id});
    area.append(this.settings);this.settings.hass=this.ha;
  }
}
if(!customElements.get("csd-panel"))customElements.define("csd-panel",CeilingSensePanel);
