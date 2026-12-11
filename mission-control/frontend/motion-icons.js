import {createElement, Maximize, Minimize, Pause, Play, Activity, ArrowUpRight} from 'lucide';
const icons = {Maximize, Minimize, Pause, Play, Activity, ArrowUpRight};
window.missionIcon = name => createElement(icons[name], {width:18,height:18,'aria-hidden':'true'}).outerHTML;
