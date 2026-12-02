# 🎬 Video Generation & Quality Guidelines (VIDEO_RULES)

> **उद्देश्य (Purpose):**  
> यह फाइल इस सिस्टम द्वारा बनाई जाने वाली हर वीडियो (YouTube Shorts 9:16 और Long-Form Explainer 16:9) के लिए क्रिएटिव, एल्गोरिदम (YouTube Retention/CTR) और Monetization-safe नियम निर्धारित करती है।  
> **Living Rules Protocol:** जब भी इस प्रोजेक्ट में कोई नया फीचर, सर्विस या आर्किटेक्चरल अपग्रेड आए, यह फाइल हमेशा **Single Source of Truth** के रूप में अपडेट की जाएगी ताकि सिस्टम का बेस कोड और प्रॉम्प्ट्स हमेशा सिंक में रहें।

---

## 🗺️ Master End-to-End Production Flowchart

```mermaid
flowchart TD
    subgraph Step1["Step 1: Ideation & Hook Architecture"]
        A["Viral Topic & Angle Generator<br/>(Gemini Flash Free / Groq)"] --> B["Section & Beat Scripting<br/>(100+ Cuts @ 3.5s/beat + 2s Dramatic Pauses)"]
    end

    subgraph Step2["Step 2: Dual-Track Asset Routing"]
        B --> C1["Narrative Audio Director<br/>(Gemini / Edge TTS)"]
        B --> C2["Visual Media Classifier<br/>(Image vs Stock Video Classifier)"]
    end

    subgraph Step3["Step 3: Parallel Asset Production"]
        C1 --> D1["Dynamic Audio Mix Engine<br/>- Speech Synthesis<br/>- Dramatic Silence Detection<br/>- Music Swell (+8dB)<br/>- Royalty-Free Audio Bed<br/>- -14 LUFS Broadcast Normalization"]
        C2 --> D2["AI Stylized Stills (60%)<br/>(Pollinations Flux / SDXL Free)<br/>- Seed & Silhouette Consistency<br/>- Ken Burns Motion (Pan/Zoom)"]
        C2 --> D3["Stock Video Footage (40%)<br/>(Pexels / Pixabay Free API)<br/>- 1080p Real Video B-Roll<br/>- Trimmed to Beat Duration"]
    end

    subgraph Step4["Step 4: 1080p Video Assembly & Safe Zones"]
        D1 & D2 & D3 --> E["FFmpeg Montage & Compositing<br/>- 1920x1080 @ 30fps Timeline<br/>- Dual-Bus Ducked Audio Mix<br/>- Fast 3-4s Visual Transitions"]
        E --> F["Dynamic Subtitle & Overlay Engine<br/>- Lower-Center Safe Zones<br/>- Yellow/White Word Highlights<br/>- On-Screen Stat Callouts"]
    end

    subgraph Step5["Step 5: Final Delivery & Publishing Kit"]
        F --> G["Final 1080p Explainer Video"]
        G --> H["YouTube Studio Publishing Package<br/>- 3 High-CTR Title Options (<60 chars)<br/>- 3 High-Contrast Thumbnails<br/>- Description with Auto-Generated Chapters<br/>- Policy Checklist (Altered Content = YES)"]
    end
```

---

## PART 1: YouTube Shorts Guidelines (9:16 Vertical, 30s–90s)

### 1.1. हुक और शुरुआत (The First 3 Seconds Hook - VVSA Booster)
* **No Slow Intros:** कभी भी "हेलो दोस्तों", "आज हम जानेंगे", या "एक समय की बात है" जैसी धीमी शुरुआत न करें।
* **Jump to Action:** पहले ही वाक्य (Beat 1) में रहस्य, डर, आश्चर्य या जिज्ञासा (curiosity gap) पैदा करें।
* **Viewer Question:** दर्शक को 3 सेकंड के अंदर लगना चाहिए: *"आगे क्या होने वाला है?"* (लक्ष्य: Viewed vs Swiped Away > 75%)।

### 1.2. संवाद और भाषा (Spoken Dialogue & Natural Flow)
* **Real Human Feel:** डायलॉग्स किताबी या रोबोटिक न हों। पात्र (Characters) ऐसे बोलें जैसे आम इंसान बात करते हैं।
* **Expressive Emotion:** हर पात्र की अपनी आवाज़ और भावना हो (गुस्सा, डर, चालाकी, पछतावा, खुशी)।
* **Dialogue Balance:** केवल नैरेटर ही न बोलता रहे; बीच-बीच में पात्रों की आपस की बातचीत वीडियो को जीवंत बनाती है।
* **Rhythm & Breath:** वाक्य छोटे और असरदार हों (8-14 शब्द प्रति बीट)। जहाँ जरूरी हो, सस्पेंस के लिए हल्का ठहराव (pause) रखें।

### 1.3. विज़ुअल्स और सीन डायरेक्शन (Cinematic Visuals 9:16 & Safe Zones)
* **Vertical First:** हर सीन 9:16 पोर्ट्रेट फ्रेम के लिए उपयुक्त हो, जिसमें मुख्य विषय मोबाइल स्क्रीन के केंद्र में साफ दिखे।
* **Mobile Safe Zones:** मुख्य चेहरे और महत्वपूर्ण एक्शन स्क्रीन के मध्य 60% हिस्से में रहें:
  - टॉप 10% (YouTube सर्च बार और कैमरा नॉच)
  - बॉटम 28% (चैनल नाम, वीडियो टाइटल और सबटाइटल्स)
  - राइट साइड 12% (Like, Comment, Share बटन)
  इन जगहों पर महत्वपूर्ण चेहरे या टेक्स्ट न हों।
* **Angle Variation:** लगातार एक जैसा कैमरा एंगल न रखें (Extreme Close-up, Dramatic Lighting, Wide Establishing Scene)।
* **No Text Clutter:** इमेज के अंदर कोई टेक्स्ट, वॉटरमार्क या लोगो न माँगें—विज़ुअल एकदम साफ और सिनेमाई हो।

### 1.4. क्लाइमेक्स, अंत और रिटेंशन लूप (Twist & Re-watch Loop)
* **Unpredictable Twist:** कहानी का मोड़ ऐसा हो जिसकी दर्शक ने उम्मीद न की हो (Suspense/Twist)।
* **Seamless Loop Potential:** अंतिम लाइन को कहानी की पहली लाइन से जोड़ें ताकि वीडियो खत्म होते ही लूप हो सके (100%+ Average Retention)।
* **Punchy Closing Line:** अंतिम लाइन दर्शक के दिमाग में सवाल या विचार छोड़ दे, जिससे लोग कमेंट करने पर मजबूर हों।

---

## PART 2: YouTube Long-Form Explainer Guidelines (16:9, 1080p Full HD, 6–10 Mins)

### 2.1. हाई-पेसिंग विज़ुअल कट्स (100+ Visual Cuts per Video)
* **No Slideshow Fatigue:** 1 फोटो को 8–10 सेकंड तक स्क्रीन पर न रखें। 8-minute की वीडियो में कम से कम **100 से 120 विज़ुअल कट्स** होने अनिवार्य हैं।
* **Cut Frequency:** हर विज़ुअल शॉट की अवधि अधिकतम **3.0 से 4.2 सेकंड** होगी।
* **Two-Beat Structure:** हर नैरेटिव पॉइंट को 2 शॉट्स में तोड़ा जाए:
  - Shot A: Context / Establishing shot (Wide landscape या conceptual setup)
  - Shot B: Impact / Detail / Reaction shot (Close-up या dynamic angle)

### 2.2. विज़ुअल वैरायटी: AI + 1080p Stock Video B-Roll (60:40 Hybrid)
* **Real Footage Integration:** वीडियो केवल AI इमेज का स्लाइडशो नहीं होगी।
* **Free Stock B-Roll:** Pexels API और Pixabay API से 1080p Full HD मोशन वीडियो क्लिप्स (Real historical, nature, city, lab, money, technology clips) डाउनलोड करके AI इमेजेस के बीच मिलाई जाएंगी।
* **Ratio:** कम से कम 40% शॉट्स रियल 1080p मोशन फुटेज होंगे, और 60% सिनेमैटिक AI इलस्ट्रेशन्स। इससे वीडियो Vox/MagnatesMedia जैसी प्रीमियम डॉक्यूमेंट्री लगती है।

### 2.3. कैरेक्टर कंसिस्टेंसी और डिफॉर्मिटी का समाधान (Free Solution)
* **Stylized Silhouette & Metaphor (Recommended):** फ्री जनरेशन में चेहरों के बिगड़ने (deformity) से बचने के लिए क्लोज़-अप इंसानी चेहरों के बजाय डार्क सिनेमैटिक सिल्हूट्स (rim light के साथ), 2D फ्लैट ज्योमेट्रिक मैस्कॉट्स, या सिम्बॉलिक विज़ुअल मेटाफ़ोर्स का उपयोग करें।
* **Seed & Prompt Anchoring:** यदि कैरेक्टर उपयोग हो रहा है, तो निश्चित Seed (`fixed_seed`) और सटीक ऑउटफ़िट/लाइटिंग डिस्क्रिप्शन को हर सीन में लॉक रखा जाए।

### 2.4. ऑडियो पेसिंग: ड्रामेटिक पॉज़ और म्यूज़िक स्वेल (Dramatic Breathing Room)
* **No Continuous TTS Train:** AI आवाज़ लगातार बिना रुके ट्रेन की तरह नहीं बोलेगी।
* **Dramatic Pauses:** हर 90–120 सेकंड में कहानी के सबसे बड़े ट्विस्ट या फैक्ट से ठीक पहले **1.5 से 2.5 सेकंड का पूर्ण सन्नाटा (Voice Stop)** होगा।
* **Music Swell:** उस सन्नाटे के दौरान बैकग्राउंड म्यूज़िक **+6dB से +8dB ऊपर (Swell)** उठेगा और एक सिनेमैटिक SFX (Riser / Sub-drop / Heartbeat) बजेगा, जिसके बाद अगली लाइन बोलेगी।
* **Sidechain Ducking:** आवाज़ चलते समय म्यूज़िक -22dB पर रहेगा, और पॉज़ में स्मूथली -12dB पर उठेगा।
* **Broadcast Loudness:** फाइनल ऑडियो मिक्स यूट्यूब ब्रॉडकास्ट स्टैंडर्ड **`-14 LUFS`** और True Peak **`-1.0 dB`** पर रहेगा।

### 2.5. रॉयल्टी-फ्री सिनेमैटिक म्यूज़िक लाइब्रेरी (No 8-Bit Synth)
* मैथमैटिकल 8-bit सिंथ वेव के बजाय `assets/music/<mood>/` से हाई-क्वालिटी, 100% रॉयल्टी-फ्री (YouTube Audio Library / CC0) ट्रैक्स लोड होंगे जो वीडियो के भावनात्मक मूड (dark, suspense, epic, emotional, warm) के अनुसार बदलेंगे।

### 2.6. 1080p डायनामिक सबटाइटल्स और ऑन-स्क्रीन हाइलाइट्स
* लॉन्ग वीडियो में `overlay=False` नहीं रहेगा।
* 1080p रेज़ोल्यूशन में स्क्रीन के निचले मध्य भाग (Lower-Center Safe Zone) में साफ, आधुनिक Sans-Serif सबटाइटल्स (3–4 शब्द प्रति चंक) पीले-सफेद हाइलाइट के साथ दिखाई देंगे।
* महत्वपूर्ण तारीखें, आंकड़े और कोटेशन्स स्क्रीन पर साफ़ विज़ुअल टेक्स्ट के रूप में आएँगे।

---

## PART 3: YouTube Monetization & Policy Compliance (Universal Rules)

* **Original Value (Reused Content Prevention):** ओरिजिनल कमेंट्री, यूनिक ड्राफ्टिंग, और मल्टी-सोर्स विज़ुअल एडिटिंग ताकि वीडियो कभी भी "Reused" या "Mass-produced AI" के तहत फ्लैग न हो।
* **Advertiser Friendly (Green Dollar Guarantee):** गाली-गलौज, अत्यधिक हिंसा, खून-खराबा या अत्यधिक संवेदनशील विषयों से 100% बचाव।
* **Synthetic Content Transparency:** YouTube Studio में अपलोड करते वक्त "Altered or synthetic content" पर "Yes" टिक किया जाएगा।
* **Title & Description Purity:** क्लिकबेट झूठ नहीं, जिज्ञासा-आधारित हुक (Curiosity Hooks) और 60 कैरेक्टर के अंदर टाइटल्स।

---

## 4. AI Generator English Prompt Directives

```text
UNIVERSAL VIDEO PRODUCTION DIRECTIVES:
1. HOOK: Beat 1 must open with instant tension, paradox, or curiosity gap (VVSA > 75%). No generic introductions.
2. PACING: Short punches of 8-11 words per beat (3.0 to 4.2 seconds max per visual cut). Never leave a visual on screen for > 4.5 seconds.
3. VISUAL HYBRID: Alternate between cinematic stylized illustration prompts and real-world 1080p stock b-roll queries (Pexels/Pixabay format).
4. DRAMATIC PAUSES: Inject explicit 2.0s silent pauses before major reveals. Background music swells dynamically during pauses.
5. AUDIO QUALITY: Natural expressive speech, sidechain ducked royalty-free music (-22dB speech / -12dB pauses), normalized to -14 LUFS.
6. RETENTION LOOP & SAFETY: Ensure compelling payoffs, high-contrast 1080p subtitle safe zones, 100% advertiser-friendly, and monetization safe.
7. LIVING RULES: Any update to the media generation pipeline must preserve this core standard and update this file accordingly.
```
