"""Shared styles for the public flow guides."""

HUB_CSS = """
.onboarding-hub{max-width:68rem}
.onboarding-hub header{padding:clamp(1rem,3vw,2rem);background:#131922;
 border:1px solid #46566e;border-radius:12px}
.onboarding-hub h1{font-size:clamp(1.5rem,3vw,2.15rem);line-height:1.25}
.onboarding-hub header p{max-width:70ch;margin:.65rem 0 0;color:#b6c3d4}
.onboarding-hub h2{margin:1.7rem 0 .65rem;font-size:1.1rem;color:var(--fg)}
.hub-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(14rem,100%),1fr));gap:.65rem}
.hub-card{padding:.75rem 1rem;border:1px solid #46566e;border-radius:10px;background:#161e29}
.hub-card h3{font-size:1rem;margin:0}
.hub-card p{margin:.3rem 0 0;color:#b6c3d4}
.hub-flow{display:block;text-decoration:none}
.hub-flow h3{color:#81c4ff;text-decoration:underline;text-underline-offset:.16em}
.hub-flow:hover,.hub-flow:focus-visible{background:#1c2a3b;outline:2px solid #81c4ff;outline-offset:2px}
.hub-steps{margin:0;padding-left:1.5rem;max-width:74ch}
.hub-steps li{margin:.3rem 0}
"""

FLOW_CSS = """
.guide-flow{--guide-surface:#131922;--guide-raised:#1c2532;--guide-border:#687995;
 --guide-text:#eaf0f6;--guide-muted:#a7b4c6;--guide-accent:#81c4ff;--guide-human:#f0bc69;
 --guide-local:#74d993;--guide-commercial:#c5a7ff}
.flow-diagram,.flow-dialog,.flow-details .flow-detail:target{
 background:var(--guide-surface);color:var(--guide-text);
 border:1px solid var(--guide-border);border-radius:10px}
.flow-diagram{overflow:auto;padding:.5rem}
.flow-diagram svg{display:block;width:100%;height:auto;min-width:48rem}
.flow-dialog{width:min(34rem,calc(100vw - 2rem));max-height:85vh;
 max-height:min(85dvh,calc(100dvh - 2rem));padding:0;overflow:auto;overscroll-behavior:contain}
.flow-dialog::backdrop{background:rgba(7,10,16,.75)}
.flow-dialog-controls{display:flex;justify-content:flex-end;position:sticky;top:0;
 background:var(--guide-surface);padding:.6rem 1rem;border-bottom:1px solid var(--guide-border)}
.flow-dialog-controls button{min-height:2.75rem;padding:.4rem .8rem;font:inherit;color:inherit;
 background:var(--guide-raised);border:1px solid var(--guide-border);border-radius:6px;cursor:pointer}
.flow-dialog-controls button:focus-visible{outline:2px solid var(--guide-accent);outline-offset:2px}
.flow-dialog-content{padding:1rem}
.flow-detail h4{margin:0 0 .5rem;font-size:1.15rem}
.flow-detail p{margin:.35rem 0;color:var(--guide-muted)}
.flow-detail dl{margin:.65rem 0 0}
.flow-detail dt{font-weight:650}
.flow-detail dd{margin:0 0 .55rem;overflow-wrap:anywhere}
.flow-details .flow-detail{display:none}
.flow-details .flow-detail:target{display:block;margin-top:.75rem;padding:1rem;scroll-margin-top:1rem}
.flow-lane{fill:var(--guide-surface);stroke:var(--guide-border)}
.flow-label,.flow-title{fill:var(--guide-text);font-size:15px;font-weight:650}
.flow-summary,.flow-edge-label{fill:var(--guide-muted);font-size:13px}
.flow-edge-label{paint-order:stroke;stroke:var(--guide-surface);stroke-width:5px;stroke-linejoin:round}
.flow-edge{fill:none;stroke:var(--guide-border);stroke-width:2}
.flow-edge.loop{stroke:var(--guide-human);stroke-dasharray:6 4}
.flow-box{fill:var(--guide-raised);stroke:var(--guide-border);stroke-width:1.25}
.flow-kind{fill:var(--guide-muted);font-size:12px;font-weight:650}
.flow-stage.human .flow-kind{fill:var(--guide-human)}
.flow-stage.local .flow-kind{fill:var(--guide-local)}
.flow-stage.commercial .flow-kind{fill:var(--guide-commercial)}
.flow-stage:hover .flow-box,.flow-stage:focus .flow-box{stroke:var(--guide-accent);stroke-width:3}
"""
