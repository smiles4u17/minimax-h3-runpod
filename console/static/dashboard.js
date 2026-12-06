async function initializeDashboard(){
  const key='media-console-card-layout-v1';
  const presetsKey='media-console-layout-presets-v1';
  function readCache(cacheKey){
    try{return JSON.parse(localStorage.getItem(cacheKey)||'{}')||{}}catch{return {}}
  }
  function writeCache(cacheKey,value){
    try{localStorage.setItem(cacheKey,JSON.stringify(value))}catch{}
  }
  const layouts=readCache(key), presets=readCache(presetsKey);
  let stored={};
  try{stored=await api('/api/dashboard-layouts',{cache:'no-store',signal:AbortSignal.timeout(2000)})}catch{}
  const sectionKey=id=>id?.replace(/:\d+$/,'');
  const readCards=cards=>cards?.filter(card=>card?.id).map(card=>({
    ...card,width:[2,3,6].includes(card.width)?card.width:3,collapsed:!!card.collapsed
  }));
  for(const section of document.querySelectorAll('main > .tab')){
    if(section.querySelector(':scope > .dashboardGrid'))continue;
    const tab=section.id,grid=document.createElement('div');grid.className='dashboardGrid';
    const candidates=[];
    const browser=tab==='browser';
    if(browser)grid.classList.add('browserDashboard');
    for(const child of [...section.children]){
      if(browser&&child.matches('.browserGrid')){
        for(const card of [...child.children])candidates.push({el:card,width:2});
      }else if(child.matches('.grid.two,.workflowBoard')&&!child.id&&[...child.children].every(x=>x.matches('.card'))){
        for(const c of [...child.children])candidates.push({el:c,width:3});
      }else if(child.matches('.card,details,.h3Section,.outputPanel'))candidates.push({el:child,width:6});
    }
    if(!candidates.length)continue;
    const toolbar=document.createElement('div');toolbar.className='dashboardToolbar';
    toolbar.innerHTML='<span>Hold a title to move a section. Choose full, half, or third width.</span><label>Saved layouts<select aria-label="Saved layouts"></select></label><button type="button" data-load disabled>Load layout</button><button type="button" data-save>Save layout</button><button type="button" data-reset title="Restore the default section order, widths, and open state.">Reset section layout</button><small data-layout-status role="status"></small>';
    const layoutSelect=toolbar.querySelector('select');
    const loadButton=toolbar.querySelector('[data-load]');
    const layoutStatus=toolbar.querySelector('[data-layout-status]');
    const remote=stored[tab]||{};
    const remotePresets=remote.presets||[];
    const remoteNames=new Set(remotePresets.map(preset=>preset.name));
    const missingPresets=(presets[tab]||[]).filter(preset=>!remoteNames.has(preset.name))
      .map(preset=>({...preset,cards:readCards(preset.cards)}));
    const cachedCurrent=readCards(layouts[tab]);
    layouts[tab]=remote.current??cachedCurrent;
    const pagePresets=presets[tab]=[...remotePresets,...missingPresets];
    let writes=Promise.resolve();
    function storePage(update,success=''){
      writes=writes.then(async()=>{
        try{
          await api('/api/dashboard-layouts/'+encodeURIComponent(tab),{
            method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(update),keepalive:!update.import
          });
          layoutStatus.textContent=success;
        }catch(error){
          layoutStatus.textContent='Console layout sync failed: '+error.message;
        }
      });
      return writes;
    }
    function showPresets(selected=''){
      layoutSelect.replaceChildren(new Option('Choose layout',''));
      for(const preset of pagePresets)layoutSelect.add(new Option(preset.name,preset.name));
      layoutSelect.value=selected;
      loadButton.disabled=!layoutSelect.value;
    }
    layoutSelect.onchange=()=>{loadButton.disabled=!layoutSelect.value};
    showPresets();
    section.insertBefore(toolbar,section.firstChild);section.appendChild(grid);
    let activePointerDrag=null,pendingDrag=null,suppressClick=false;
    function canReorder(moving,target){
      if(!target||moving.dataset.locked==='true')return false;
      const cards=[...grid.children].filter(card=>card.dataset.layoutId);
      const from=cards.indexOf(moving), to=cards.indexOf(target);
      if(from<0||to<0||from===to)return false;
      return !cards.slice(Math.min(from,to),Math.max(from,to)+1).some(card=>card.dataset.locked==='true');
    }
    function updateCards(){for(const record of records)record.update()}
    let packingFrame=0;
    const rowSize=4;
    const rowGap=16;
    function queuePacking(){
      if(!packingFrame)packingFrame=requestAnimationFrame(pack);
    }
    function pack(){
      packingFrame=0;
      if(!grid.getBoundingClientRect().width)return;
      const cards=[...grid.children].filter(card=>!card.classList.contains('cardDragging'));
      const desktop=window.matchMedia('(min-width:851px)').matches;
      function measureRows(){
        const heights=cards.map(card=>card.getBoundingClientRect().height);
        cards.forEach((card,index)=>{
          const rows=desktop?'span '+Math.max(1,Math.ceil((heights[index]+rowGap)/rowSize)):'';
          if(card.style.gridRowEnd!==rows)card.style.gridRowEnd=rows;
        });
      }
      for(const card of cards)delete card.dataset.widePair;
      measureRows();
      if(!desktop)return;
      const slots=cards.map(card=>({card,rect:card.getBoundingClientRect(),width:Number(card.dataset.span)}));
      for(const {card,rect,width} of slots){
        if(width!==3)continue;
        const neighbors=slots.filter(slot=>slot.card!==card&&
          slot.rect.top<rect.bottom-1&&slot.rect.bottom>rect.top+1);
        if(neighbors.length&&neighbors.every(slot=>slot.width===2)){
          const sameSide=neighbors.every(slot=>slot.rect.right<=rect.left+1)||
            neighbors.every(slot=>slot.rect.left>=rect.right-1);
          if(sameSide)card.dataset.widePair='true';
        }
      }
      measureRows();
    }
    const resizeObserver=new ResizeObserver(queuePacking);
    resizeObserver.observe(grid);
    const childObserver=new MutationObserver(queuePacking);
    childObserver.observe(grid,{childList:true});
    window.addEventListener('resize',queuePacking);
    function clearPending(){if(pendingDrag){clearTimeout(pendingDrag.timer);pendingDrag=null}}
    const records=candidates.map(({el,width},index)=>{
      const title=((el.querySelector(':scope > summary strong')||el.querySelector('h2,h3,summary'))?.textContent||'Section '+(index+1)).trim();
      const id=tab+':'+(el.id||title.toLowerCase().replace(/[^a-z0-9]+/g,'-'))+':'+index;
      const saved=(layouts[tab]||[]).find(x=>x.id===id||sectionKey(x.id)===sectionKey(id))||{};
      el.dataset.layoutId=id;el.classList.add('dashboardCard');el.dataset.span=String([2,3,6].includes(saved.width)?saved.width:width);
      el.dataset.locked=String(saved.locked===true);
      const bar=document.createElement('div');bar.className='cardLayoutBar';
      const grip=document.createElement('button');grip.type='button';grip.className='cardDragGrip';grip.textContent='⠿ '+title;grip.title='Click to expand/collapse; hold to move';grip.setAttribute('aria-label','Drag section: '+title);grip.draggable=false;
      const actions=document.createElement('div');actions.className='cardLayoutActions';
      function action(icon,label,callback){
        const button=document.createElement('button');
        button.type='button';
        button.textContent=icon;
        button.title=label;
        button.setAttribute('aria-label',label+': '+title);
        button.onclick=callback;
        actions.append(button);
        return button;
      }
      const earlier=action('←','Move section earlier',()=>{const prev=el.previousElementSibling;if(canReorder(el,prev)){grid.insertBefore(el,prev);updateCards();save()}});
      const later=action('→','Move section later',()=>{const next=el.nextElementSibling;if(canReorder(el,next)){grid.insertBefore(next,el);updateCards();save()}});
      const widthButtons=[[6,'Full row'],[3,'Half row'],[2,'Third row']].map(([span,label])=>{
        const button=action('',label,()=>{el.dataset.span=String(span);update();save()});
        button.className='cardWidthButton';
        button.dataset.width=String(span);
        if(span===3)button.title='Half row, expanding to two thirds beside third-width cards';
        return button;
      });
      const lock=action('','Lock section position',()=>{
        el.dataset.locked=String(el.dataset.locked!=='true');
        updateCards();
        save();
      });
      lock.className='cardLockButton';
      const collapse=action('−','Collapse or expand section',()=>{
        if(el.tagName==='DETAILS')el.open=!el.open;
        else el.classList.toggle('dashboardCollapsed');
        update();
        save();
      });
      function update(){
        const locked=el.dataset.locked==='true';
        earlier.disabled=!canReorder(el,el.previousElementSibling);
        later.disabled=!canReorder(el,el.nextElementSibling);
        lock.textContent=locked?'🔒':'🔓';
        lock.setAttribute('aria-pressed',String(locked));
        lock.title=locked?'Unlock section position':'Lock section position';
        grip.title=locked?'Position locked. Click to expand/collapse.':'Click to expand/collapse; hold to move';
        for(const button of widthButtons){
          button.disabled=locked;
          button.setAttribute('aria-pressed',String(button.dataset.width===el.dataset.span));
        }
        const open=el.tagName==='DETAILS'?el.open:!el.classList.contains('dashboardCollapsed');
        collapse.textContent=open?'−':'+';
        collapse.setAttribute('aria-expanded',String(open));
      }
      bar.append(grip,actions);
      if(el.tagName==='DETAILS'){
        el.querySelector(':scope > summary').appendChild(bar);bar.addEventListener('click',e=>e.preventDefault());
        if(saved.collapsed!==undefined)el.open=!saved.collapsed;
        el.addEventListener('toggle',()=>{update();save()});
      }else{el.prepend(bar);el.classList.toggle('dashboardCollapsed',!!saved.collapsed)}
      // Use pointer dragging rather than native HTML5 DnD: native dragging on a
      // button suppresses pointermove events in several Chromium/browser builds.
      bar.addEventListener('click',e=>{
        if(e.target.closest('.cardLayoutActions'))return;
        e.preventDefault();e.stopPropagation();
        if(suppressClick){suppressClick=false;return}
        if(el.tagName==='DETAILS')el.open=!el.open;else el.classList.toggle('dashboardCollapsed');update();save();
      });
      bar.addEventListener('pointerdown',e=>{
        if(el.dataset.locked==='true'||e.target.closest('.cardLayoutActions')||e.button!==0||activePointerDrag)return;
        clearPending();suppressClick=false;e.stopPropagation();
        bar.setPointerCapture?.(e.pointerId);
        pendingDrag={pointerId:e.pointerId,timer:setTimeout(()=>{
        pendingDrag=null;
        const rect=el.getBoundingClientRect(),placeholder=document.createElement('div');
        placeholder.className='cardDragPlaceholder';
        placeholder.style.height=Math.max(72,rect.height)+'px';
        placeholder.dataset.span=el.dataset.span;
        grid.insertBefore(placeholder,el);
        activePointerDrag={el,grid,grip,placeholder,pointerId:e.pointerId,offsetX:e.clientX-rect.left,offsetY:e.clientY-rect.top,startX:e.clientX,startY:e.clientY,moved:false,originalNext:el.nextSibling};
        el.classList.add('cardDragging');
        el.style.width=rect.width+'px';el.style.position='fixed';el.style.left=rect.left+'px';el.style.top=rect.top+'px';
        el.style.zIndex='1000';el.style.pointerEvents='none';
        suppressClick=true;
        },300)};
      });
      bar.addEventListener('pointerup',finishPointerDrag);
      bar.addEventListener('pointercancel',finishPointerDrag);
      bar.addEventListener('lostpointercapture',finishPointerDrag);
      el.addEventListener('dragover',e=>{if([...e.dataTransfer.types].includes('application/x-console-card')){e.preventDefault();el.classList.add('cardDropTarget')}});
      el.addEventListener('dragleave',e=>{if(!el.contains(e.relatedTarget))el.classList.remove('cardDropTarget')});
      el.addEventListener('drop',e=>{const id=e.dataTransfer.getData('application/x-console-card'),moving=[...grid.children].find(x=>x.dataset.layoutId===id);el.classList.remove('cardDropTarget');if(!moving)return;e.preventDefault();e.stopPropagation();if(!canReorder(moving,el))return;const after=e.clientY>el.getBoundingClientRect().top+el.offsetHeight/2;grid.insertBefore(moving,after?el.nextSibling:el);updateCards();save()});
      const details=[...el.querySelectorAll('details[data-layout-details][id]')];
      const detailDefaults=Object.fromEntries(details.map(detail=>[detail.id,detail.open]));
      for(const detail of details){
        detail.open=saved.details?.[detail.id]??detail.open;
        detail.addEventListener('toggle',save);
      }
      const subsections=details.filter(detail=>detail.hasAttribute('data-layout-subsection'));
      const subsectionParent=subsections[0]?.parentElement;
      const getSubsections=()=>subsectionParent?[...subsectionParent.children].filter(child=>subsections.includes(child)):[];
      const moveButtons=new Map();
      function updateSubsectionButtons(){
        const current=getSubsections();
        current.forEach((detail,i)=>{
          const [up,down]=moveButtons.get(detail);
          up.disabled=i===0;
          down.disabled=i===current.length-1;
        });
      }
      for(const detail of subsections){
        const summary=detail.querySelector('summary');
        const actions=document.createElement('span');
        actions.className='dashboardSubsectionActions';
        const title=summary.textContent.trim();
        const buttons=[-1,1].map(direction=>{
          const button=document.createElement('button');
          button.type='button';
          button.textContent=direction<0?'↑':'↓';
          button.title=`Move ${title} ${direction<0?'up':'down'}`;
          button.setAttribute('aria-label',button.title);
          button.onclick=event=>{
            event.preventDefault();
            event.stopPropagation();
            const current=getSubsections(), neighbor=current[current.indexOf(detail)+direction];
            if(!neighbor)return;
            const focused=document.activeElement===button;
            subsectionParent.insertBefore(detail,direction<0?neighbor:neighbor.nextSibling);
            updateSubsectionButtons();
            if(focused)(button.disabled?summary:button).focus();
            save();
          };
          actions.appendChild(button);
          return button;
        });
        moveButtons.set(detail,buttons);
        summary.appendChild(actions);
      }
      function restoreSubsections(order){
        if(!subsectionParent)return;
        const rank=new Map((Array.isArray(order)?order:[]).map((key,i)=>[key,i]));
        const ordered=[...subsections].sort((a,b)=>(rank.get(a.id)??rank.size)-(rank.get(b.id)??rank.size));
        if(getSubsections().some((detail,i)=>detail!==ordered[i])){
          for(const detail of ordered)subsectionParent.appendChild(detail);
        }
        updateSubsectionButtons();
      }
      restoreSubsections(saved.subsection_order);
      update();return {el,id,index,defaultWidth:width,update,details,detailDefaults,getSubsections,restoreSubsections};
    });
    const order=(layouts[tab]||[]).map(x=>sectionKey(x.id));
    const rank=record=>{const index=order.indexOf(sectionKey(record.id));return index<0?10000+record.index:index};
    records.sort((a,b)=>rank(a)-rank(b));
    for(const r of records){
      grid.appendChild(r.el);
      resizeObserver.observe(r.el);
    }
    updateCards();
    queuePacking();
    let lastSnapshot=JSON.stringify(snapshot());
    if((!remote.current&&cachedCurrent)||missingPresets.length){
      void storePage({import:true,...(!remote.current&&cachedCurrent?{current:cachedCurrent}:{}),presets:missingPresets});
    }
    for(const child of [...section.children])if(child.matches('.grid.two,.workflowBoard,.browserGrid')&&!child.children.length)child.remove();
    function snapshot(){
      return [...grid.children].filter(el=>el.dataset.layoutId).map(el=>{
        const record=records.find(record=>record.el===el);
        const order=record.getSubsections().map(detail=>detail.id);
        return {
          id:el.dataset.layoutId,
          width:Number(el.dataset.span),
          locked:el.dataset.locked==='true',
          collapsed:el.tagName==='DETAILS'?!el.open:el.classList.contains('dashboardCollapsed'),
          details:Object.fromEntries(record.details.map(detail=>[detail.id,detail.open])),
          ...(order.length?{subsection_order:order}:{})
        };
      });
    }
    function save(){
      queuePacking();
      const current=snapshot(), signature=JSON.stringify(current);
      if(signature===lastSnapshot)return;
      lastSnapshot=signature;
      layouts[tab]=current;
      writeCache(key,layouts);
      void storePage({current});
    }
    function applyLayout(layout){
      const positions=new Map(layout.map((card,index)=>[sectionKey(card.id),index]));
      const ordered=[...records].sort((a,b)=>(positions.get(sectionKey(a.id))??layout.length+a.index)-(positions.get(sectionKey(b.id))??layout.length+b.index));
      for(const record of ordered){
        const {el,id,defaultWidth,details,detailDefaults}=record;
        const card=layout[positions.get(sectionKey(id))];
        el.dataset.span=String([2,3,6].includes(card?.width)?card.width:defaultWidth);
        el.dataset.locked=String(card?.locked===true);
        if(el.tagName==='DETAILS')el.open=!card?.collapsed;
        else el.classList.toggle('dashboardCollapsed',!!card?.collapsed);
        for(const detail of details)detail.open=card?.details?.[detail.id]??detailDefaults[detail.id];
        record.restoreSubsections(card?.subsection_order);
        grid.appendChild(el);
      }
      updateCards();
      save();
    }
    toolbar.querySelector('[data-save]').onclick=async()=>{
      const name=window.prompt('Name this page layout',layoutSelect.value)?.trim();
      if(!name)return;
      if(name.length>100){layoutStatus.textContent='Use a layout name of up to 100 characters.';return}
      const existing=pagePresets.find(preset=>preset.name===name);
      if(existing&&!window.confirm('Replace the saved layout "'+name+'"?'))return;
      const cards=snapshot();
      const preset={name,cards};
      if(existing)Object.assign(existing,preset);
      else pagePresets.push(preset);
      layouts[tab]=cards;
      lastSnapshot=JSON.stringify(cards);
      writeCache(presetsKey,presets);
      writeCache(key,layouts);
      showPresets(name);
      layoutStatus.textContent='Saving layout…';
      await storePage({current:cards,presets:[preset]},'Layout saved');
    };
    loadButton.onclick=()=>{
      const preset=pagePresets.find(item=>item.name===layoutSelect.value);
      if(preset)applyLayout(preset.cards);
    };
    function finishPointerDrag(e){
      if(pendingDrag&&e.pointerId===pendingDrag.pointerId)clearPending();
      const drag=activePointerDrag;if(!drag||e.pointerId!==drag.pointerId)return;
      if(e.type==='pointercancel'){drag.moved=false;drag.grid.insertBefore(drag.placeholder,drag.originalNext?.parentElement===drag.grid?drag.originalNext:null)}
      drag.grid.insertBefore(drag.el,drag.placeholder);drag.placeholder.remove();
      drag.el.classList.remove('cardDragging');drag.el.style.removeProperty('width');drag.el.style.removeProperty('position');drag.el.style.removeProperty('left');drag.el.style.removeProperty('top');drag.el.style.removeProperty('z-index');drag.el.style.removeProperty('pointer-events');
      const moved=drag.moved;activePointerDrag=null;if(moved){suppressClick=true;for(const r of records)r.update();save();}

    }
    toolbar.querySelector('[data-reset]').onclick=()=>{applyLayout([]);showPresets()};
    document.addEventListener('pointermove',e=>{
      const drag=activePointerDrag;if(!drag||e.pointerId!==drag.pointerId)return;
      if(!drag.moved&&Math.hypot(e.clientX-drag.startX,e.clientY-drag.startY)<4)return;
      drag.moved=true;e.preventDefault();
      drag.el.style.left=(e.clientX-drag.offsetX)+'px';drag.el.style.top=(e.clientY-drag.offsetY)+'px';
      const target=document.elementFromPoint(e.clientX,e.clientY)?.closest?.('.dashboardCard');
      if(!target||target.parentElement!==drag.grid||!canReorder(drag.el,target))return;
      const rect=target.getBoundingClientRect();
      const sameRow=Math.abs(drag.placeholder.getBoundingClientRect().top-rect.top)<8;
      const after=sameRow?e.clientX>rect.left+rect.width/2:e.clientY>rect.top+rect.height/2;
      const anchor=after?target.nextSibling:target;
      if(anchor!==drag.placeholder)grid.insertBefore(drag.placeholder,anchor);
      if(e.clientY>window.innerHeight-70)window.scrollBy(0,18);
      else if(e.clientY<90)window.scrollBy(0,-18);
    });
    document.addEventListener('pointerup',finishPointerDrag);
    document.addEventListener('pointercancel',finishPointerDrag);
    const cancelDrag=()=>{clearPending();if(activePointerDrag)finishPointerDrag({type:'pointercancel',pointerId:activePointerDrag.pointerId})};
    window.addEventListener('blur',cancelDrag);
    document.addEventListener('keydown',e=>{if(e.key==='Escape')cancelDrag()});
  }
  writeCache(key,layouts);
  writeCache(presetsKey,presets);
}
