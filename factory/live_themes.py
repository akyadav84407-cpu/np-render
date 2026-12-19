"""Level themes for the Couple Ring Challenge live: every level is a small new story with its own lines, banner and mood.

Each line: (speaker, text, speaker mood, other mood). Moods: happy, laugh, pout, surprised, love, shy, proud.
When an AI key is available the show also asks the free AI for brand-new themes in this same shape, so a long live
keeps getting fresh lines; these hand-written ones are the always-available base (no line repeats until all are used).
"""
import json
import random

THEMES = [
    {"name": "Chai ki shart", "banner": "SHART: haarne wala chai banayega", "sky": "morning", "start": [
        ("girl", "Aaj ki shart: jo haarega wo chai banayega!", "proud", "surprised"),
        ("boy", "Adrak wali ya elaichi wali, abhi se bata do.", "laugh", "pout")],
     "mid": [("girl", "Elaichi wali, aur saath me biscuit bhi!", "happy", "surprised"),
             ("boy", "Pehle jeet toh lo, madam ji.", "laugh", "pout"),
             ("boy", "Mujhe toh chai ki khushbu abhi se aa rahi hai.", "love", "laugh"),
             ("girl", "Haan, tumhare haath ki banayi hui!", "laugh", "surprised"),
             ("girl", "Ye peela ring mujhe de do, please.", "love", "happy"),
             ("boy", "Chai ke badle de dunga, deal?", "proud", "pout")],
     "win": [("girl", "Shart poori! Ab chai ka intezaar hai.", "love", "shy"),
             ("boy", "Theek hai, aaj chai ke saath pakode bhi.", "happy", "love")]},
    {"name": "Speed round", "banner": "SPEED ROUND: jaldi jaldi!", "sky": "morning", "start": [
        ("boy", "Speed round! Isme sochne ka time nahi.", "proud", "surprised"),
        ("girl", "Tum toh normal round me bhi nahi sochte!", "laugh", "pout")],
     "mid": [("boy", "Jaldi, jaldi, ghadi chal rahi hai!", "surprised", "laugh"),
             ("girl", "Haath kaanp rahe hain tumhare, dekho!", "laugh", "shy"),
             ("girl", "Ruko ruko, ye neela galat jagah gaya!", "surprised", "surprised"),
             ("boy", "Nahi, ye meri secret technique hai.", "proud", "pout"),
             ("boy", "Bas do move aur, phir hum champion!", "happy", "happy"),
             ("girl", "Champion nahi, chai-pion!", "laugh", "laugh")]},
    {"name": "Mummy ka phone", "banner": "Mummy ka phone aaya hai!", "sky": "evening", "start": [
        ("girl", "Shh! Mummy ka phone aa raha hai, dheere khelo.", "surprised", "surprised"),
        ("boy", "Mummy ko bolo hum padhai kar rahe hain.", "laugh", "pout")],
     "mid": [("girl", "Ye puzzle bhi toh padhai hi hai, dimaag ki!", "proud", "laugh"),
             ("boy", "Wah, kya baat boli. Mummy bhi maan jayengi.", "happy", "proud"),
             ("boy", "Mummy ne pucha khaana khaya? Haan bol do.", "laugh", "surprised"),
             ("girl", "Jhooth nahi bolte. Pehle level, phir khaana.", "pout", "shy"),
             ("girl", "Lal ring idhar, peela udhar, done!", "happy", "surprised"),
             ("boy", "Tum toh mummy jaisi expert nikli.", "love", "shy")],
     "win": [("boy", "Mummy ko bata do, beta jeet gaya!", "proud", "laugh"),
             ("girl", "Beta nahi, team jeeti. Hum dono!", "love", "love")]},
    {"name": "Gaana bet", "banner": "SHART: haarne wala gaana gayega", "sky": "evening", "start": [
        ("boy", "Is baar jo haarega, wo ek gaana gayega!", "proud", "surprised"),
        ("girl", "Tumhara gaana sun ke toh chidiya bhi ud jayegi.", "laugh", "pout")],
     "mid": [("boy", "Meri awaaz mein jaadu hai, sabko pata hai.", "proud", "laugh"),
             ("girl", "Haan, jaadu jo sabko sula deta hai!", "laugh", "pout"),
             ("girl", "Mera favourite ring hamesha hara wala.", "happy", "happy"),
             ("boy", "Aur mera favourite tum ho.", "love", "shy"),
             ("girl", "Filmy mat bano, khelo!", "shy", "love"),
             ("boy", "Achha achha, dhyan puzzle pe.", "happy", "laugh")],
     "win": [("girl", "La la laa! Dekho, gaana bhi ho gaya.", "laugh", "laugh"),
             ("boy", "Taali bajao sab log, comment mein!", "happy", "happy")]},
    {"name": "Baarish", "banner": "Bahar baarish ho rahi hai", "sky": "rain", "start": [
        ("girl", "Bahar baarish ho rahi hai, kitna achha mausam hai.", "love", "happy"),
        ("boy", "Baarish, puzzle aur tum. Perfect shaam.", "love", "shy")],
     "mid": [("girl", "Baarish mein pakode khane ka mann hai.", "happy", "surprised"),
             ("boy", "Puzzle khatam, phir pakode pakka.", "proud", "happy"),
             ("boy", "Ye ring bhi baarish ki boond jaisa phisal gaya!", "surprised", "laugh"),
             ("girl", "Haath sookhe rakho, champion ji.", "laugh", "pout"),
             ("girl", "Dekho, bijli chamki! Darr gaye?", "laugh", "surprised"),
             ("boy", "Main? Bilkul nahi. Bas thoda sa.", "shy", "laugh")],
     "win": [("boy", "Level khatam, ab pakode ki baari!", "happy", "love"),
             ("girl", "Aur garam chai bhi, baarish wali.", "love", "happy")]},
    {"name": "Ulta round", "banner": "ULTA ROUND: aaj Pinky sikhayegi", "sky": "morning", "start": [
        ("girl", "Aaj main teacher, tum student. Dhyan se suno!", "proud", "surprised"),
        ("boy", "Yes madam! Homework bhi milega kya?", "laugh", "proud")],
     "mid": [("girl", "Pehla rule: ek rang, ek dande pe.", "proud", "happy"),
             ("boy", "Samajh gaya, madam. Main hoshiyaar student hoon.", "happy", "laugh"),
             ("girl", "Doosra rule: teacher se behas nahi.", "pout", "shy"),
             ("boy", "Ye rule toh har ghar mein chalta hai.", "laugh", "pout"),
             ("boy", "Madam, kya main ye ring utha sakta hoon?", "shy", "proud"),
             ("girl", "Ijazat hai. Dhyan se!", "happy", "happy")],
     "win": [("girl", "Shabaash student! Poore number.", "proud", "love"),
             ("boy", "Teacher bhi best, student bhi best!", "love", "happy")]},
    {"name": "Cricket commentary", "banner": "Aaj ki commentary: Raju", "sky": "morning", "start": [
        ("boy", "Namaskar doston, Raju ki live commentary mein swagat hai!", "proud", "laugh"),
        ("girl", "Aur aaj ki star player hain, Pinky!", "proud", "happy")],
     "mid": [("boy", "Pinky ne ring uthaya, aur kya shot maara hai!", "surprised", "proud"),
             ("girl", "Chauka! Nahi nahi, chhakka!", "laugh", "laugh"),
             ("boy", "Ab Raju ki batting, dil thaam ke baithiye.", "proud", "laugh"),
             ("girl", "Ye toh no ball tha, umpire main hoon!", "pout", "surprised"),
             ("boy", "Third umpire ko dekh lete hain, matlab comments ko!", "laugh", "happy"),
             ("girl", "Comment mein batao, out tha ya nahi?", "happy", "happy")],
     "win": [("boy", "Aur match khatam! Kya zabardast khel tha!", "happy", "love"),
             ("girl", "Player of the match: hum dono.", "love", "love")]},
    {"name": "Bachpan ki yaad", "banner": "Bachpan ki yaadein", "sky": "evening", "start": [
        ("girl", "Bachpan mein tum kaunsa game khelte the?", "happy", "surprised"),
        ("boy", "Chhupan chhupai! Aur main kabhi pakda nahi jaata tha.", "proud", "laugh")],
     "mid": [("girl", "Main toh gudiya ki shaadi karwati thi.", "love", "laugh"),
             ("boy", "Aur gudde ki baraat mein main naachta tha!", "laugh", "laugh"),
             ("boy", "Tab bhi tum aise hi gussa karti thi?", "laugh", "pout"),
             ("girl", "Tab main aur bhi zyada cute thi!", "proud", "shy"),
             ("girl", "Ye rang dekh ke Holi yaad aa gayi.", "happy", "happy"),
             ("boy", "Agli Holi mein pehla rang tumhe lagaunga.", "love", "shy")],
     "win": [("girl", "Bachpan jaisa maza aa gaya aaj.", "love", "happy"),
             ("boy", "Hum toh abhi bhi bachche hi hain.", "laugh", "laugh")]},
    {"name": "Diet plan", "banner": "Aaj se diet shuru... shayad", "sky": "morning", "start": [
        ("boy", "Aaj se meri diet shuru, koi meetha nahi!", "proud", "surprised"),
        ("girl", "Achha? Toh fridge mein jo rasgulle the, wo kahan gaye?", "laugh", "shy")],
     "mid": [("boy", "Wo rasgulle khud gayab ho gaye, main nahi jaanta.", "shy", "laugh"),
             ("girl", "Tumhare muh pe chaashni lagi hai, detective!", "laugh", "surprised"),
             ("girl", "Ye peela ring bilkul jalebi jaisa hai.", "happy", "love"),
             ("boy", "Diet ke time pe aisi baatein mat karo!", "pout", "laugh"),
             ("boy", "Level jeeta toh ek rasgulla allowed hai.", "proud", "happy"),
             ("girl", "Sirf ek. Main gin rahi hoon.", "pout", "shy")],
     "win": [("boy", "Jeet gaye! Ab rasgulla meri jeb mein.", "laugh", "pout"),
             ("girl", "Aadha mera. Team ka hissa!", "love", "love")]},
    {"name": "Dimaag wala level", "banner": "MUSHKIL LEVEL: dimaag lagao", "sky": "night", "start": [
        ("girl", "Ye level mushkil lag raha hai, dhyan se.", "surprised", "surprised"),
        ("boy", "Mushkil? Mere liye toh bachchon ka khel hai.", "proud", "laugh")],
     "mid": [("boy", "Ruko, ruko, ye wala soch ke karna padega.", "surprised", "laugh"),
             ("girl", "Bachchon ka khel tha na? Kya hua?", "laugh", "shy"),
             ("girl", "Pehle khaali danda bhar lo, phir aage.", "proud", "happy"),
             ("boy", "Wah, tumhara dimaag toh computer hai!", "love", "proud"),
             ("boy", "Comment wale bhi help karo, kaunsa ring pehle?", "happy", "happy"),
             ("girl", "Sabse upar wala lal, wahi pehle!", "proud", "surprised")],
     "win": [("girl", "Dekha! Teamwork se mushkil bhi aasaan.", "proud", "love"),
             ("boy", "Dimaag tumhara, haath mere. Perfect jodi.", "love", "shy")]},
    {"name": "Shopping list", "banner": "Puzzle ke baad shopping!", "sky": "evening", "start": [
        ("girl", "Level ke baad bazaar chalna hai, list taiyar hai.", "happy", "surprised"),
        ("boy", "List kitni lambi hai? Pehle se dar lag raha hai.", "surprised", "laugh")],
     "mid": [("girl", "Bas thodi si: sabzi, chudiyaan, aur ek chhota sa purse.", "love", "surprised"),
             ("boy", "Chhota sa purse ka matlab bada sa bill.", "laugh", "pout"),
             ("boy", "Main bas golgappe ke liye chalunga.", "happy", "happy"),
             ("girl", "Golgappe toh pehle khayenge, deal!", "happy", "love"),
             ("girl", "Ye rang wali chudiyaan bhi lungi, dekho!", "love", "shy"),
             ("boy", "Tumpe har rang achha lagta hai.", "love", "shy")],
     "win": [("boy", "Level khatam, ab golgappe pakke!", "happy", "happy"),
             ("girl", "Teekhe wale, aur extra meethi chutney.", "laugh", "love")]},
    {"name": "Raat ke taare", "banner": "Taaron wali raat", "sky": "night", "start": [
        ("boy", "Dekho, aaj aasmaan mein kitne taare hain.", "love", "happy"),
        ("girl", "Ek taara tumhare jaisa chamak raha hai.", "shy", "love")],
     "mid": [("boy", "Aur sabse chamakdaar wala tum ho.", "love", "shy"),
             ("girl", "Bas bas, ab puzzle pe dhyan do!", "shy", "laugh"),
             ("girl", "Raat ho gayi, phir bhi tum jeet nahi paaye.", "laugh", "pout"),
             ("boy", "Abhi raat baaki hai, madam.", "proud", "laugh"),
             ("boy", "Ek wish maangu? Ye level hum jeetein.", "happy", "happy"),
             ("girl", "Wish poori hogi, bas neela ring idhar karo.", "happy", "surprised")],
     "win": [("girl", "Wish poori ho gayi! Dekha?", "love", "love"),
             ("boy", "Taare bhi taali baja rahe hain.", "happy", "love")]},
]

AI_PROMPT = """Write ONE new short level for a cute, family-friendly cartoon couple live (Raju = boy, Pinky = girl) who play a colour-ring
sort puzzle and lovingly tease each other in Hinglish (Roman script). Give a fresh everyday Indian situation, NOT one of: {used}.
Return JSON {{"name":"2-4 words","banner":"max 5 words","sky":"morning|evening|night|rain",
"start":[2 lines],"mid":[6 lines],"win":[2 lines]}}; each line = ["boy|girl","text max 10 words","mood","mood of the other"],
moods from: happy, laugh, pout, surprised, love, shy, proud. Lines alternate speakers, feel like a real conversation, no politics,
no religion, nothing romantic beyond sweet teasing, no brands, no real people."""

MOODS = {"happy", "laugh", "pout", "surprised", "love", "shy", "proud"}


def ai_theme(used_names):
    """A brand-new theme from the free AI, or None."""
    try:
        from . import llm
        d = llm.ask_json(AI_PROMPT.format(used=", ".join(used_names[-30:])))
        def lines(key, n):
            out = []
            for x in d.get(key, [])[:n]:
                who, text, m1, m2 = (list(x) + ["happy", "happy"])[:4]
                if who in ("boy", "girl") and str(text).strip():
                    out.append((who, str(text).strip()[:70], m1 if m1 in MOODS else "happy", m2 if m2 in MOODS else "happy"))
            return out
        t = {"name": str(d.get("name", "Naya level"))[:30], "banner": str(d.get("banner", ""))[:40],
             "sky": d.get("sky") if d.get("sky") in ("morning", "evening", "night", "rain") else "morning",
             "start": lines("start", 2), "mid": lines("mid", 6), "win": lines("win", 2)}
        if len(t["start"]) == 2 and len(t["mid"]) >= 4 and len(t["win"]) == 2:
            return t
    except Exception:  # noqa: BLE001
        pass
    return None


def all_lines(theme):
    return theme["start"] + theme["mid"] + theme.get("win", [])


def shuffled(seed=None):
    t = [json.loads(json.dumps(x)) for x in THEMES]
    random.Random(seed).shuffle(t)
    return t
