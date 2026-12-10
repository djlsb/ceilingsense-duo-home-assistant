const css = `
  :host{display:block;color:var(--primary-text-color);font-family:var(--ha-font-family-body,system-ui,sans-serif)}
  ha-card,section{display:block;background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:16px;padding:18px;margin-bottom:14px}
  h2,h3{margin:0 0 .6em;line-height:1.15}p{line-height:1.45}button,select,input{font:inherit;min-height:40px}
  .row{display:flex;align-items:end;gap:8px;flex-wrap:wrap}label{display:grid;gap:4px;margin:8px 0}
  button{cursor:pointer;padding:.4em .8em}input,select{max-width:100%}a{color:var(--primary-color)}
  output,pre{display:block;white-space:pre-wrap;overflow-wrap:anywhere}output{padding:8px 0}
  .values{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:12px}
  .reading{padding:12px;background:var(--secondary-background-color);border-radius:10px}.reading strong{display:block;font-size:1.2em}
  .quiet{color:var(--secondary-text-color)}`;

function node(tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
}
function input(type, value) {
  const element = node("input");
  element.type = type;
  if (value !== undefined) element.value = value;
  return element;
}
function choice(items, value) {
  const element = node("select");
  for (const [id, title] of items) element.add(new Option(title, id));
  if (value !== undefined) element.value = value;
  return element;
}
function label(text, field) {
  const element = node("label", text);
  element.append(field);
  return element;
}
function button(text, action) {
  const element = node("button", text);
  element.type = "button";
  element.onclick = async () => {
    if (element.disabled) return;
    element.disabled = true;
    try { await action(); } finally { element.disabled = false; }
  };
  return element;
}

function displayReading(value, unit) {
  const reading = Number(value);
  if (value !== "" && Number.isFinite(reading)) {
    if (unit === "°C" || unit === "°F") {
      const celsius = unit === "°C" ? reading : (reading - 32) * 5 / 9;
      return celsius.toFixed(1) + " °C / " + (celsius * 9 / 5 + 32).toFixed(1) + " °F";
    }
    const pascalsPerUnit = {Pa: 1, hPa: 100, mbar: 100, kPa: 1000, bar: 100000, psi: 6894.757293, inHg: 3386.389, mmHg: 133.322387};
    if (Object.hasOwn(pascalsPerUnit, unit)) {
      const pascals = reading * pascalsPerUnit[unit];
      return (pascals / 6894.757293).toFixed(2) + " psi / " + (pascals / 3386.389).toFixed(2) + " inHg";
    }
  }
  return [value, unit].filter(Boolean).join(" ");
}

class CeilingSenseReadings extends HTMLElement {
  constructor() { super(); this.attachShadow({mode:"open"}); }
  setConfig(config) {
    if (!config.entry || !config.device) throw Error("Select a linked CeilingSense device.");
    this.config = config;
    this.last = "";
  }
  set hass(hass) {
    if (!this.config) return;
    const {device, entry, title} = this.config;
    const ids = Object.keys(hass.entities || {}).length
      ? Object.entries(hass.entities).filter(([,e]) => e.device_id === device).map(([id]) => id)
      : this.config.entities || [];
    const states = ids.map(id => hass.states[id]).filter(s => s && /^(binary_sensor|sensor)\./.test(s.entity_id))
      .map(s => [s.attributes.friendly_name || s.entity_id, s.state, s.attributes.unit_of_measurement || ""]);
    const signature = JSON.stringify([states, hass.user.is_admin, title, entry]);
    if (signature === this.last) return;
    this.last = signature;
    const style = node("style",css), card = node("ha-card"), readings = node("div");
    readings.className = "values";
    for (const [name,value,unit] of states) {
      const row = node("div",name); row.className = "reading";
      row.append(node("strong", displayReading(value, unit))); readings.append(row);
    }
    card.append(node("h2",title || "CeilingSense Duo"),readings);
    if (!states.length) card.append(node("p","Waiting for device readings."));
    if (hass.user.is_admin) {
      const link = node("a","Device setup, map and settings");
      link.href = "/ceilingsense-setup?entry="+encodeURIComponent(entry);
      const p = node("p"); p.append(link); card.append(p);
    }
    this.shadowRoot.replaceChildren(style,card);
  }
  getCardSize() {return 4;}
}

export function detectionFrame(unit, call) {
  const frame = node("iframe");
  frame.title = "Device detection map and zone editor";
  frame.style.cssText = "display:block;height:calc(100dvh - 68px);min-height:420px;width:100%;border:0";
  const params = new URLSearchParams({
    radar: unit.model.includes("2460") ? "ld2460" : "ld2450",
    still: Number(["pair2450","pair2460","closetPair2450","closetPair2460"].includes(unit.model))
  });
  frame.onload = () => {
    if (!frame.isConnected) return;
    frame.contentWindow.radarCall = (op, data) => {
      if (!["zones", "zones/change", "floor-plan", "floor-plan/change"].includes(op)) {
        throw Error("Unsupported map operation.");
      }
      return call(op, data);
    };
    frame.contentWindow.dispatchEvent(new frame.contentWindow.Event("radar-ready"));
  };
  frame.src = "/ceilingsense-assets/map.html?" + params;
  return frame;
}

class CeilingSenseDetectionMap extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode: "open"});
  }

  setConfig(config) {
    if (!config.entry) throw Error("Set entry to the linked CeilingSense device.");
    this.entry = config.entry;
    this.showMap();
  }

  set hass(value) {
    this.ha = value;
    this.showMap();
  }

  showMap() {
    if (!this.ha || !this.entry) return;
    const admin = this.ha.user.is_admin;
    const key = this.entry + "/" + admin;
    if (this.mapKey === key) return;
    this.mapKey = key;
    this.shadowRoot.replaceChildren();
    if (!admin) return;

    const entry = this.entry;
    const call = (op, data = {}) => this.ha.callWS({type: "ceilingsense_duo/control", op, entry, data});
    const card = node("ha-card");
    const status = node("p", "Loading the detection map…");
    status.setAttribute("role", "status");
    card.append(status);
    this.shadowRoot.append(node("style", css), card);
    call("info").then(unit => {
      if (!this.shadowRoot.contains(card)) return;
      if (unit.mapped) status.replaceWith(detectionFrame(unit, call));
      else status.textContent = "Link an IP-connected tracking radar in CeilingSense setup to open its detection map.";
    }).catch(error => {
      status.textContent = error.message || "Could not load the detection map.";
    });
  }

  getCardSize() {return 9;}
}

class CeilingSenseSettings extends HTMLElement {
  constructor() {super(); this.attachShadow({mode:"open"});}
  setConfig(config) {this.config=config;}
  set hass(value) {
    this.ha=value;
    if (this.enableInput && this.enableId) {
      const state = value.states[this.enableId]?.state;
      this.enableInput.disabled = !["on","off"].includes(state);
      this.enableInput.checked = state === "on";
    }
    if(this.config && value.user.is_admin && !this.loaded) {this.loaded=true;this.render();}
  }
  call(op,data={}) {return this.ha.callWS({type:"ceilingsense_duo/control",op,entry:this.config.entry,data});}
  async perform(action) {
    try {await action();}
    catch (error) {this.status.textContent=error.message || "The request failed.";}
  }
  async render() {
    const root=this.shadowRoot;
    this.status=node("output"); this.status.setAttribute("role","status");
    const controls=node("div");
    root.replaceChildren(node("style",css),this.status,controls);
    await this.perform(async()=>{
      const [info,prefs]=await Promise.all([this.call("info"),this.call("preferences")]);
      const section=(name)=>{
        const el=node("section");el.append(node("h3",name));controls.append(el);return el;
      };
      const action=(name,fn)=>button(name,()=>this.perform(fn));
      const friendly=id=>this.ha.states[id]?.attributes.friendly_name || id;
      const entities=(domain)=>Object.keys(this.ha.states).filter(id=>id.startsWith(domain+".")).sort().map(id=>[id,friendly(id)]);
      const occupancy=section("Presence source");
      const source=choice(info.entities.filter(id=>id.startsWith("binary_sensor.")).map(id=>[id,friendly(id)]),info.presence || undefined);
      occupancy.append(label("Native device presence entity",source),action("Use this source",async()=>{
        await this.call("source",{entity:source.value});this.status.textContent="Device presence source saved.";
      }));
      const lights=section("Lighting and scenes");
      const enabled=input("checkbox");enabled.checked=prefs.enabled;
      this.enableInput = enabled; this.enableId = info.automation_entity;
      lights.append(label("Enable this device’s lighting automation",enabled));
      enabled.onchange=()=>this.perform(async()=>{
        const desired=enabled.checked;enabled.checked=!desired;
        const result=await this.call("enable",{enabled:desired});enabled.checked=result.enabled;
      });
      const fields={};
      const field=(key,name,el)=>{fields[key]=el;lights.append(label(name,el));};
      field("mode","Control mode",choice([["lights","Selected lights"],["scenes","Scenes"]],prefs.mode));
      const list=choice(entities("light"));list.multiple=true;list.size=Math.min(7,Math.max(3,list.options.length));
      for(const o of list.options)o.selected=prefs.lights.includes(o.value);
      field("lights","Lights (select one or more)",list);
      for(const k of ["on_scene","off_scene"])field(k,k==="on_scene"?"Arrival scene":"Departure scene",choice([["","Select a scene"],...entities("scene")],prefs[k]));
      const limits={brightness:[1,100],hold:[0,90],on_delay:[0,600],off_delay:[0,600],on_fade:[0,120],off_fade:[0,120]};
      const names={brightness:"Brightness (%)",hold:"Still-presence hold (s)",on_delay:"Arrival delay (s)",off_delay:"Departure delay (s)",on_fade:"Fade in (s)",off_fade:"Fade out (s)"};
      for(const [key,[min,max]] of Object.entries(limits)) {
        const el=input("number",prefs[key]);Object.assign(el,{min,max,step:1,required:true});field(key,names[key],el);
      }
      lights.append(action("Save lighting settings",async()=>{
        const settings={};
        for(const [k,el] of Object.entries(fields)) {
          if(!el.reportValidity())return;
          settings[k]=k==="lights"?[...el.selectedOptions].map(o=>o.value):el.type==="number"?el.valueAsNumber:el.value;
        }
        const result=await this.call("save",{revision:prefs.revision,settings});prefs.revision=result.revision;
        this.status.textContent="Lighting settings saved.";
      }));
      const calibration=section("Calibrate environmental readings");
      calibration.append(node("p","Enter the difference between your reference and the native reading. Temperature offsets are in °C. A +1 °C offset is +1.8 °F."));
      for(const [kind,name] of [["temperature","Temperature offset (°C)"],["lux","Illuminance offset (lx)"]]) {
        const el=input("number",info.offsets[kind] || 0);el.step="any";el.required=true;
        const source=info.readings?.[kind]?.raw;
        const current=source && this.ha.states[source];
        if(current && !["unknown","unavailable"].includes(current.state)) {
          const unit=current.attributes.unit_of_measurement || "";
          const line=node("p","Native "+(kind==="lux"?"illuminance":"temperature")+": "+current.state+" "+unit+".");
          const reference=input("number");reference.step="any";reference.required=true;
          calibration.append(line,label("Reference reading ("+unit+")",reference),action("Apply reference reading",async()=>{
            if(!reference.reportValidity())return;
            const state=this.ha.states[source];
            if(!state || state.attributes.unit_of_measurement!==unit || !Number.isFinite(Number(state.state)))throw Error("Refresh to check the native reading and units.");
            const difference=reference.valueAsNumber-Number(state.state);
            const offset=kind==="temperature" && unit==="°F"?difference*5/9:difference;
            const result=await this.call("calibrate",{kind,offset,expected:info.offsets[kind] || 0});
            info.offsets=result;el.value=result[kind];this.status.textContent="Reference applied.";
          }));
        }
        calibration.append(label(name,el),action("Save "+name,async()=>{
          if(!el.reportValidity())return;
          const result=await this.call("calibrate",{kind,offset:el.valueAsNumber,expected:info.offsets[kind] || 0});
          info.offsets=result;el.value=result[kind];this.status.textContent="Calibration saved.";
        }));
      }
      if(info.linked && ["single2460","pair2460","closet2460","closetPair2460"].includes(info.model))
        {
          controls.prepend(calibration);calibration.querySelector("h3").textContent="Room calibration";
          lights.querySelector("h3").textContent="Room lighting";
          const visibility=()=>{
            fields.lights.parentElement.hidden=fields.mode.value!=="lights";
            fields.brightness.parentElement.hidden=fields.mode.value!=="lights";
            for(const key of ["on_scene","off_scene"])fields[key].parentElement.hidden=fields.mode.value!=="scenes";
          };
          fields.mode.addEventListener("change",visibility);visibility();
          if(info.model==="single2460")fields.hold.parentElement.hidden=true;
          controls.append(occupancy);
          root.append(node("style",`:host{display:block;max-width:740px;margin:auto;padding:16px 12px 36px}
            h3{font-size:1.16rem}section{padding:16px;margin-bottom:12px}input,select,button{color:inherit;min-height:44px;border:1px solid var(--divider-color);border-radius:8px;background:var(--primary-background-color);padding:6px 9px;box-sizing:border-box}
            label[hidden]{display:none}fieldset{border:0;border-top:1px solid var(--divider-color);padding:12px 0;margin:12px 0}legend{font-weight:600}button{margin:3px}button:disabled{opacity:.5}`));
          this.ld2460(section("LD2460 tracking radar"), action);
        }
      if(info.linked && ["pair2450","closet2450","closetPair2450"].includes(info.model))
        this.hardware(section("LD2450 tracking radar"),"hardware",action);
      if(info.linked && ["pair2450","pair2460","closetStill","closetPair2450","closetPair2460"].includes(info.model))
        this.hardware(section("LD2410C presence radar"),"stationary",action);
    });
  }
  ld2460(box, action) {
    const commands = [
      ["version","Read firmware version"], ["mode","Read mounting mode"], ["geometry","Read side-mount height and tilt"],
      ["sector","Read detection sector"], ["sensitivity","Read sensitivity (firmware dependent)"],
      ["set-mode","Set mounting mode",["side","ceiling"]], ["set-reporting","Target reporting",["on","off"]],
      ["set-geometry","Set side-mount geometry",["Height (cm)","Tilt (hundredths of a degree)"]],
      ["set-sector","Set detection sector",["Distance (tenths of a meter)","Start (tenths of a degree)","End (tenths of a degree)"]],
      ["set-sensitivity","Set sensitivity (firmware dependent)",["high","medium","low"]],
      ["set-baud","Set radar baud",[9600,19200,38400,57600,115200,230400,256000,460800]],
      ["sync","Find current radar baud"], ["restart","Restart radar"], ["factory-reset","Restore radar factory settings"]
    ];
    let revision;
    const output=node("output");output.setAttribute("role","status");
    const run=async(key,value)=>{
      const reply=await this.call("ld2460",{action:key,value,revision});
      revision=reply.revision;output.textContent=reply.message;return reply.message;
    };
    const groups=[
      ["Installation",["mode","set-mode","geometry","set-geometry"]],
      ["Detection range and sensitivity",["sector","set-sector","sensitivity","set-sensitivity"]],
      ["Tracking",["set-reporting"]],
      ["Firmware and maintenance",["version","sync","set-baud","restart","factory-reset"]]
    ];
    for(const [title,keys] of groups){
      const group=node("fieldset");group.append(node("legend",title));box.append(group);
      for(const key of keys){
        const [,name,options]=commands.find(item=>item[0]===key);
        const row=node("div");group.append(row);
        const numeric=key==="set-sector"||key==="set-geometry";
        let field;const numbers=[];
        if(numeric)for(const caption of options){
          const element=input("number","");element.step="1";element.required=true;
          numbers.push(element);row.append(label(caption,element));
        } else if(options){
          field=choice(options.map(x=>[String(x),String(x)]),"");
          const prompt=new Option("Choose a value","","",true);prompt.disabled=true;field.prepend(prompt);field.value="";
          row.append(label(name,field));
        }
        row.append(action(options ? (key==="set-reporting"?"Apply target reporting":name) : name,async()=>{
          if(numbers.some(el=>!el.reportValidity())||(field&&!field.value))return;
          if(key==="factory-reset"&&!window.confirm("Restore LD2460 factory settings?"))return;
          if(!revision && !["version","mode","geometry","sector","sensitivity","sync"].includes(key))await run("version");
          await run(key,numeric?numbers.map(el=>el.valueAsNumber):key==="set-baud"?Number(field.value):field?.value);
          row.append(output);
        }));
      }
    }
    box.append(output,node("p","Side-mount height and tilt apply in side mode. Radar firmware updates use the USB maintenance bridge and Hi-Link’s updater."));
  }
  hardware(box,op,action) {
    const summary=node("pre"), editor=node("div");
    let report;
    const read=async(data={})=>{
      const next=await this.call(op,data);
      report=next;editor.replaceChildren();
      summary.textContent=["Firmware "+next.firmware,"UART "+next.baud+" baud","Bluetooth "+(next.bluetooth?"on":"off")].join(" · ");
      const apply=(name,field,element,get,warning)=>{
        editor.append(label(name,element),action("Apply "+name,async()=>{
          if(warning && !window.confirm(warning))return;
          await read({field,value:get(element),expected:report});this.status.textContent="Radar settings read back.";
        }));
      };
      apply("Bluetooth","bluetooth",choice([["1","On"],["0","Off"]],next.bluetooth?"1":"0"),e=>e.value==="1");
      const rates=[9600,19200,38400,57600,115200,230400,256000,460800];
      const rateOptions=rates.map((baud,index)=>[String(op==="hardware"?baud:index+1),baud.toLocaleString()+" baud"]);
      apply("UART speed","baud",choice(rateOptions,op==="hardware"?next.baud:rates.indexOf(next.baud)+1),e=>Number(e.value),"Change the UART speed and restart this radar?");
      const advanced=node("details"),heading=node("summary","Advanced settings");advanced.append(heading);
      const write=async(field,value)=>{
        await read({field,value,expected:report});this.status.textContent=report.message || "Command acknowledged. Settings refreshed.";
      };
      if(op==="hardware") {
        apply("Tracking mode","mode",choice([["1","Single target"],["2","Multiple targets"]],String(next.mode)),e=>Number(e.value));
        const mask=choice([["0","Disabled"],["1","Include rectangles"],["2","Exclude rectangles"]],String(next.mask));
        advanced.append(label("Radar’s own coordinate filter",mask),node("p","These three hardware rectangles affect the module’s target output before Home Assistant detection zones are applied. Use four zeroes to leave a rectangle unused."));
        const coords=[];
        for(let i=0;i<3;i++) {
          const row=node("div");row.className="row";
          ["X1","Y1","X2","Y2"].forEach((axis,j)=>{
            const f=input("number",next.corners[i*4+j]);Object.assign(f,{min:j%2===0?-6000:0,max:6000,step:1,required:true});
            coords.push(f);row.append(label("Rectangle "+(i+1)+" · "+axis+" (mm)",f));
          });
          advanced.append(row);
        }
        advanced.append(action("Apply radar rectangles",async()=>{
          if(coords.every(e=>e.reportValidity()))await write("zones",{mask:Number(mask.value),corners:coords.map(e=>e.valueAsNumber)});
        }));
        const targets=node("output");
        advanced.append(action("Read live targets",async()=>{
          const result=await this.call(op,{read:"targets"});
          targets.textContent=result.targets.map(t=>"Slot "+t.slot+": "+t.x_mm+" × "+t.y_mm+" mm · "+t.speed_cms+" cm/s").join("\n") || "No targets.";
        }),targets);
      } else {
        const fields={};
        for(const [key,name,max] of [["moving","Last moving gate",8],["stationary","Last still gate",8],["timeout","Occupancy timeout (s)",65535]]) {
          const el=input("number",next[key]);Object.assign(el,{min:key==="timeout"?0:2,max,step:1,required:true});fields[key]=el;editor.append(label(name,el));
        }
        editor.append(action("Apply range and timeout",async()=>{
          if(!Object.values(fields).every(x=>x.reportValidity()))return;
          await read({field:"range",value:Object.fromEntries(Object.entries(fields).map(([k,e])=>[k,e.valueAsNumber])),expected:report});
          this.status.textContent="Range and timeout read back.";
        }));
        if(next.sample)summary.textContent+="\nDetection distance "+next.sample.detection_cm+" cm";
        const gate=choice(next.moving_thresholds.map((_,i)=>[String(i),"Gate "+i+" · "+(i*next.spacing).toFixed(2)+" m"]));
        const moving=input("range"),still=input("range"),movingValue=node("output"),stillValue=node("output");
        for(const f of [moving,still])Object.assign(f,{min:0,max:100,step:1});
        const showSensitivity=()=>{movingValue.textContent=moving.value+" / 100";stillValue.textContent=still.disabled?"Fixed at this distance":still.value+" / 100";};
        const showGate=()=>{
          const i=Number(gate.value);moving.value=100-next.moving_thresholds[i];still.value=100-next.stationary_thresholds[i];still.disabled=i<2;showSensitivity();
        };
        gate.onchange=showGate;moving.oninput=still.oninput=showSensitivity;showGate();
        advanced.append(label("Distance gate",gate),label("Moving sensitivity",moving),movingValue,label("Still sensitivity",still),stillValue,action("Save gate sensitivity",()=>write("gate",{gate:Number(gate.value),moving:100-Number(moving.value),stationary:100-Number(still.value)})));
        const spacing=choice([["0.75","0.75 m"],["0.2","0.20 m"]],next.spacing);
        advanced.append(label("Gate spacing",spacing),action("Apply gate spacing",async()=>{if(window.confirm("Restart the radar with this gate spacing?"))await write("spacing",Number(spacing.value));}));
        if(next.light_mode!==undefined) {
          const mode=choice([["0","Disabled"],["1","Below threshold"],["2","Above threshold"]],next.light_mode);
          const threshold=input("number",next.light_threshold);Object.assign(threshold,{min:0,max:255,step:1,required:true});
          const idle=choice([["0","Low"],["1","High"]],next.out_level);
          advanced.append(label("Light gate",mode),label("Threshold",threshold),label("OUT idle level",idle),action("Save light gate and output",async()=>{if(threshold.reportValidity())await write("light",{light_mode:Number(mode.value),light_threshold:threshold.valueAsNumber,out_level:Number(idle.value)});}));
        }
        if(next.sample)advanced.append(action(next.sample.engineering?"Disable engineering readings":"Enable engineering readings",()=>write("engineering",!next.sample.engineering)));
        if(next.background_supported) {
          const duration=input("number","30");Object.assign(duration,{min:10,max:120,step:1,required:true});
          advanced.append(label("Background learning duration (s)",duration),action("Learn the empty area",async()=>{
            if(duration.reportValidity() && window.confirm("Start background learning in an empty area?"))await write("background",duration.valueAsNumber);
          }),action("Read learning status",()=>write("background_status",null)));
        }
        const password=input("password");password.autocomplete="new-password";password.minLength=6;password.maxLength=6;password.required=true;
        advanced.append(label("New six-character radar Bluetooth password",password),action("Change radar password",async()=>{
          if(password.reportValidity() && window.confirm("Change this radar’s Bluetooth password?"))await write("password",password.value);
        }));
      }
      for(const [name,field] of [["Restart radar","restart"],["Restore radar factory settings","reset"]]) {
        advanced.append(action(name,async()=>{
          if(window.confirm(name+" for this sensor? Detection may pause."))await write(field,null);
        }));
      }
      editor.append(advanced);
    };
    box.append(action("Read settings",()=>read()),summary,editor);
  }
}
if(!customElements.get("ceilingsense-readings"))customElements.define("ceilingsense-readings",CeilingSenseReadings);
if(!customElements.get("ceilingsense-detection-map"))customElements.define("ceilingsense-detection-map",CeilingSenseDetectionMap);
if(!customElements.get("ceilingsense-settings"))customElements.define("ceilingsense-settings",CeilingSenseSettings);
