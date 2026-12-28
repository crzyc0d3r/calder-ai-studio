// Code 39 subset for Calder's CC-00-0000 nameplates. The image stays on the device.
const plateReader = (() => {
  const symbols = '0123456789C-*'
  const widths = [0x034,0x121,0x061,0x160,0x031,0x130,0x070,0x025,0x124,0x064,0x148,0x085,0x094]
  const registered = /^\*CC-\d\d-\d{4}\*$/

  function barcode(serial) {
    let pos = 20, bars = []
    for (const char of '*' + serial + '*') {
      const mask = widths[symbols.indexOf(char)]
      for (let i=0; i<9; i++) {
        const width = mask & (256>>i) ? 6 : 2
        if (i%2 === 0) bars.push('<rect x="'+pos+'" width="'+width+'" height="66"/>')
        pos += width
      }
      pos += 2
    }
    return '<svg xmlns="http://www.w3.org/2000/svg" width="'+(pos+20)+'" height="94" viewBox="0 0 '+(pos+20)+' 94"><rect width="100%" height="100%" fill="white"/><g transform="translate(0 4)">'+bars.join('')+'</g><text text-anchor="middle" x="50%" y="88" font-family="monospace" font-size="15">'+serial+'</text></svg>'
  }

  function decode(runs) {
    // Each character has nine alternating bars and spaces, three wide.
    const pattern = []
    for (let start=0; start+8<runs.length; start+=2) {
      const group = runs.slice(start,start+9)
      const sorted = [...group].sort((a,b)=>a-b)
      if (sorted[6] < 1.28 * sorted[5] || sorted[8] > 6*sorted[0]) {
        pattern.push('?')
        continue
      }
      const bits = group.reduce((n,w)=>n*2+Number(w>=sorted[6]),0)
      pattern.push(symbols[widths.indexOf(bits)] || '?')
    }
    for (let i=0; i+55<pattern.length; i++) {
      if (pattern[i]!=='*') continue
      const value = Array.from({length:12},(_,j)=>pattern[i+j*5]).join('')
      if (registered.test(value)) return value.slice(1,-1)
    }
    return null
  }

  function row(line) {
    const min=Math.min(...line), max=Math.max(...line)
    if (max-min < 60) return null
    const limit=(max+min)/2, runs=[]
    let i=0
    while (i<line.length && line[i]>limit) i++
    while (i<line.length) {
      let j=i, dark=line[i]<=limit
      while (i<line.length && (line[i]<=limit)===dark) i++
      runs.push(i-j)
    }
    if (runs.length%2===0) runs.pop()
    return decode(runs) || decode(runs.reverse())
  }

  async function read(file) {
    if (!['image/jpeg','image/png','image/webp'].includes(file.type) || file.size>8000000)
      throw new Error('Choose a JPEG, PNG or WebP under 8 MB.')
    const bmp=await createImageBitmap(file)
    const factor=Math.min(1,2000/Math.max(bmp.width,bmp.height))
    const canvas=document.createElement('canvas')
    canvas.width=Math.ceil(bmp.width*factor)
    canvas.height=Math.ceil(bmp.height*factor)
    const ctx=canvas.getContext('2d',{willReadFrequently:true})
    ctx.drawImage(bmp,0,0,canvas.width,canvas.height)
    bmp.close()
    const counts=new Map()
    for (let j=1;j<45;j++) {
      const pixels=ctx.getImageData(0,Math.floor(j*canvas.height/45),canvas.width,1).data
      const line=Array.from({length:canvas.width},(_,i)=>(pixels[4*i]+pixels[4*i+1]+pixels[4*i+2])/3)
      const serial=row(line)
      if (serial) counts.set(serial,(counts.get(serial) || 0)+1)
    }
    const matches=[...counts].filter(([,hits])=>hits>=3)
    if (matches.length!==1) throw new Error('Use a clear, level close-up of one Code 39 nameplate.')
    return matches[0][0]
  }
  return {barcode,row,read}
})()
if (typeof module !== 'undefined') module.exports = plateReader
