import { NextRequest, NextResponse } from "next/server";
export const runtime = "nodejs";
export const maxDuration = 60;
type Entry = { quantity?: number; card?: { name?: string } };
type Page = { data?: Entry[]; totalPages?: number };
function collectionId(input: string): string | null {
 try { const u=new URL(input); if(!["moxfield.com","www.moxfield.com"].includes(u.hostname.toLowerCase())) return null; return u.pathname.match(/\/collection\/([\w-]+)/i)?.[1] ?? null; } catch { return null; }
}
async function fetchPage(id: string, page: number): Promise<Page> {
 const q=new URLSearchParams({sortType:"cardName",sortDirection:"ascending",pageNumber:String(page),pageSize:"100",playStyle:"paperDollars",pricingProvider:"tcgplayer"});
 const urls=["https://api2.moxfield.com/v1/collections/"+encodeURIComponent(id)+"?"+q,"https://api2.moxfield.com/v1/collections/search/"+encodeURIComponent(id)+"?"+q];
 let status=0;
 for(const url of urls){const r=await fetch(url,{headers:{Accept:"application/json","User-Agent":"Vectra-MTG-Collection-Importer/0.1 (read-only)"},cache:"no-store"});if(r.ok)return await r.json() as Page;status=r.status;if(status!==404)break;}
 if(status===403||status===429)throw new Error("Moxfield blocked or rate-limited this request. Confirm the collection is public and try again later.");
 throw new Error("Moxfield did not return this collection (HTTP "+status+"). Check that the link is a public collection share URL.");
}
export async function POST(req:NextRequest){
 try{
  const body=await req.json() as {url?:string};const id=body.url?collectionId(body.url.trim()):null;
  if(!id)return NextResponse.json({error:"Enter a Moxfield collection share URL like https://www.moxfield.com/collection/…"}, {status:400});
  const counts=new Map<string,number>();let page=1;let pages=1;
  do{const data=await fetchPage(id,page);if(!Array.isArray(data.data))throw new Error("Moxfield returned an unexpected collection format; its endpoint may have changed.");pages=Math.min(data.totalPages||1,100);for(const row of data.data){const name=row.card?.name?.trim();const qty=Number(row.quantity||0);if(name&&Number.isFinite(qty)&&qty>0)counts.set(name,(counts.get(name)||0)+qty);}page++;if(page<=pages)await new Promise(r=>setTimeout(r,300));}while(page<=pages);
  const cards=[...counts.entries()].map(([name,quantity])=>({name,quantity})).sort((a,b)=>a.name.localeCompare(b.name));
  if(!cards.length)throw new Error("No cards were found. Make sure the collection contains cards and is public.");
  return NextResponse.json({cards,totalCards:cards.reduce((s,c)=>s+c.quantity,0),totalUnique:cards.length});
 }catch(e){return NextResponse.json({error:e instanceof Error?e.message:"Collection import failed."},{status:502});}
}
