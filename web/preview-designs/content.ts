export const themes = [
 {id:'a',name:'星轨',subtitle:'系统观测台',english:'SYSTEM OBSERVATORY',mood:'精密 · 沉浸 · 科技',headline:['看见系统，','正在发生。'],description:'从一次点击，走进一台计算机的内部。让抽象的机制，成为可观察、可操作的过程。',motion:'轨道流光 / 分层处理器 / 状态脉冲',color:'#72eedc'},
 {id:'b',name:'纸间',subtitle:'交互手册',english:'NOTES ON OPERATING SYSTEMS',mood:'书卷 · 从容 · 探索',headline:['慢慢读懂，','亲手走通。'],description:'一本可以动手的操作系统手册。把概念读明白，把过程走一遍，把答案留给自己。',motion:'图解描线 / 页间展开 / 轻缓入场',color:'#bd4b32'},
 {id:'c',name:'跃迁',subtitle:'游乐实验室',english:'A LITTLE SYSTEM. BIG IDEAS.',mood:'明快 · 好奇 · 动手',headline:['别只背概念。','把系统玩明白！'],description:'让进程排个队，给内存搬个家。每一次尝试，都能看见一个“原来如此”。',motion:'任务方块漂浮 / 弹性反馈 / 几何转场',color:'#d6f260'},
 {id:'d',name:'信号',subtitle:'现代工坊',english:'READ. RUN. UNDERSTAND.',mood:'鲜明 · 理性 · 有力量',headline:['抽象到此。','理解开始。'],description:'拆开操作系统的复杂机制。用一条时间线、一张页表、一次独立作答，建立真正的理解。',motion:'信号扫描 / 轨道推进 / 数字切换',color:'#ff6b35'},
] as const;
export const pages=[{id:'home',label:'展示首页',en:'Overview'},{id:'desk',label:'我的学习',en:'Workspace'},{id:'read',label:'读懂机制',en:'Read'},{id:'lab',label:'动手实验',en:'Explore'},{id:'quiz',label:'独立练习',en:'Practice'}];
export const chapters=[['01','操作系统概述','从资源管理、抽象与服务，认识操作系统的角色。'],['02','进程与线程','区分正在运行、等待CPU与等待I/O。'],['03','CPU调度','比较已经到达的任务，选择下一段CPU工作。'],['04','同步与死锁','并发访问共享资源时，怎样守住规则。'],['05','内存与虚拟内存','把程序地址映射到物理内存，理解缺页。'],['06','文件系统','从文件名、目录到磁盘上的数据。'],['07','I/O与设备','理解中断、DMA与输入输出的协作。'],['08','存储与磁盘','比较访问时间与寻道路径。']];
export const questions=[
 {id:'predict',topic:'CPU调度',title:'短任务来了，立刻换人吗？',prompt:'A在0时刻到达，需要7个时间单位；B在2时刻到达，需要4个时间单位。采用SRTF、忽略切换开销。2时刻到达事件处理后，谁运行？',options:['A继续运行','切换到B','CPU等待下一个任务'],correct:1,why:['此时A还剩5，B需要4；SRTF比较剩余需求，因此应该切换。','正确。A剩余5，B需要4，B的剩余工作更短。','A和B都已到达且可运行，CPU没有必要空等。'],hints:['先计算A在2时刻还剩多少工作。','7−2=5，再与B的4比较。'],rule:'SRTF在任务到达等调度时机比较剩余需求；只有更短才抢占。'},
 {id:'transfer',topic:'换一个情境',title:'到达和完成发生在同一时刻。',prompt:'D(0,5)、E(1,2)、F(3,1)，括号表示到达时间与CPU需求。采用SRTF，忽略切换开销。在3时刻处理完到达和完成事件后，谁运行？',options:['D','E','F'],correct:2,why:['D在0–1执行，剩余4；F只需要1，应先执行F。','E在1–3已执行完，不再参与就绪队列比较。','正确。E恰好完成，F需要1，小于D剩余的4。'],hints:['先排出0–3的执行顺序。','D执行0–1，E执行1–3；现在比较D与F。'],rule:'每次比较之前，先处理这一时刻的到达与完成事件。'},
 {id:'paging',topic:'地址转换',title:'偏移不变，页框换了。',prompt:'页大小为512字节，逻辑地址1537。对应页已在内存，页表给出的页框号为9。物理地址是多少？',options:['1537','4609','5129'],correct:1,why:['逻辑地址不能直接当作物理地址，要先查页表。','正确。1537=3×512+1，物理地址=9×512+1=4609。','应使用页框9乘以页大小512，再加偏移1。'],hints:['先拆出页号和页内偏移。','1537=3×512+1。把页号3换成页框9，偏移1保持。'],rule:'物理地址=页框号×页大小+页内偏移；页不存在时先处理缺页。'}
] as const;
export const storageKey='os-design-mvp-20261014-v1';
