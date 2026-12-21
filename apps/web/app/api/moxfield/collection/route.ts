import { NextRequest, NextResponse } from "next/server";
export const runtime = "nodejs";
export const maxDuration = 60;
type Entry = { quantity?: number; card?: { name?: string }; name?: string };
type Page = { data?: Entry[]; totalPages?: number };
function sourceFromUrl(input: string): { kind: "collection" | "deck"; id: string } | null {
 try { const u = new URL(input); if (!["moxfield.com","www.moxfield.com"].includes(u.hostname.toLowerCase())) return null;
  const collection = u.pathname.match(/\/collection\/([\w-]+)/i)?.[1]; if (collection) return {kind:"collection",id:collection};
  const deck = u.pathname.match(/\/decks\/(?:all\/)?([\w-]+)/i)?.[1]; if (deck) return {kind:"deck",id:deck}; return null;
 } catch { return null; }
}
async function fetchCollectionPage(id:string,page:number):Promise<Page>{
 const q=new URLSearchParams({sortType:"cardName",sortDirection:"ascending",pageNumber:String(page),pageSize:"100",playStyle:"paperDollars",pricingProvider:"tcgplayer"});
 const urls=["https://api2.moxfield.com/v1/collections/"+encodeURIComponent(id)+"?"+q,"https://api2.moxfield.com/v1/collections/search/"+encodeURIComponent(id)+"?"+q]; let status=0;
 for(const url of urls){const response=await fetch(url,{headers:{Accept:"application/json","User-Agent":"Vectra-MTG-Collection-Importer/0.2 (read-only)"},cache:"no-store"});if(response.ok)return await response.json() as Page;status=response.status;if(status!==404)break;}
 if(status===403||status===429)throw new Error("Moxfield blocked or rate-limited this request. Confirm the collection is public and try again later.");
 throw new Error("Moxfield did not return this collection (HTTP "+status+"). Check that the link is a public collection share URL.");
}
async function fetchDeck(id:string):Promise<any>{
 const urls=["https://api2.moxfield.com/v2/decks/all/"+encodeURIComponent(id),"https://api2.moxfield.com/v3/decks/all/"+encodeURIComponent(id)];let status=0;
 for(const url of urls){const response=await fetch(url,{headers:{Accept:"application/json","User-Agent":"Vectra-MTG-Collection-Importer/0.2 (read-only)"},cache:"no-store"});if(response.ok)return await response.json();status=response.status;if(status!==404)break;}
 if(status===403||status===429)throw new Error("Moxfield blocked or rate-limited this request. Confirm the deck is public and try again later.");
 throw new Error("Moxfield did not return this deck (HTTP "+status+"). Check that the link is a public deck URL.");
}
type BoardEntry={quantity?:number;card?:{name?:string};name?:string};
function addBoard(counts:Map<string,number>,board:any){
 if(!board||typeof board!=="object")return;
 const entries=board.cards&&typeof board.cards==="object"?board.cards:board;
 for(const [key,row] of Object.entries(entries) as [string,BoardEntry][]){
  if(key==="count"||!row||typeof row!=="object")continue;
  const name=(row.card?.name||row.name||key||"").trim();
  const quantity=Number(row.quantity??1);
  if(name&&Number.isFinite(quantity)&&quantity>0)counts.set(name,(counts.get(name)||0)+quantity);
 }
}
export async function POST(req:NextRequest){
 try{
  const body=await req.json() as {url?:string};const source=body.url?sourceFromUrl(body.url.trim()):null;
  if(!source)return NextResponse.json({error:"Enter a public Moxfield collection link or deck link."},{status:400});
  const counts=new Map<string,number>();let sourceName:string|undefined;
  if(source.kind==="deck"){
   const deck=await fetchDeck(source.id);sourceName=typeof deck.name==="string"?deck.name:undefined;
   addBoard(counts,deck.mainboard);addBoard(counts,deck.commanders);
   if(counts.size===0&&deck.boards&&typeof deck.boards==="object"){addBoard(counts,deck.boards.mainboard?.cards || deck.boards.mainboard);addBoard(counts,deck.boards.commanders?.cards || deck.boards.commanders);}
  }else{
   let page=1;let pages=1;do{const data=await fetchCollectionPage(source.id,page);if(!Array.isArray(data.data))throw new Error("Moxfield returned an unexpected collection format; its endpoint may have changed.");
    pages=Math.min(data.totalPages||1,100);for(const row of data.data){const name=(row.card?.name||row.name||"").trim();const quantity=Number(row.quantity??0);if(name&&Number.isFinite(quantity)&&quantity>0)counts.set(name,(counts.get(name)||0)+quantity);}
    page++;if(page<=pages)await new Promise(resolve=>setTimeout(resolve,300));
   }while(page<=pages);
  }
  const cards=[...counts.entries()].map(([name,quantity])=>({name,quantity})).sort((a,b)=>a.name.localeCompare(b.name));
  if(!cards.length)throw new Error("No cards were found. Make sure the Moxfield list is public and contains cards.");
  const totalCards=cards.reduce((sum,card)=>sum+card.quantity,0);
  return NextResponse.json({cards,totalCards,totalUnique:cards.length,sourceType:source.kind,sourceName});
 }catch(error){return NextResponse.json({error:error instanceof Error?error.message:"Moxfield import failed."},{status:502});}
}