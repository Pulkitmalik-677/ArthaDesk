/* Original English and Hindi investor lessons. Examples are hypothetical. */
(function(root,factory){const data=factory();if(typeof module==='object'&&module.exports)module.exports=data;else root.ArthaLearningData=data;})(typeof globalThis!=='undefined'?globalThis:this,function(){return {
  "languages": [
    {
      "id": "en",
      "label": "English",
      "nativeLabel": "English"
    },
    {
      "id": "hi",
      "label": "Hindi",
      "nativeLabel": "हिन्दी"
    }
  ],
  "topics": [
    {
      "id": "basics",
      "labels": {
        "en": "Market basics",
        "hi": "बाज़ार की बुनियाद"
      }
    },
    {
      "id": "investing",
      "labels": {
        "en": "Investing & risk",
        "hi": "निवेश और जोखिम"
      }
    },
    {
      "id": "charts",
      "labels": {
        "en": "Reading charts",
        "hi": "चार्ट पढ़ना"
      }
    },
    {
      "id": "evidence",
      "labels": {
        "en": "News & evidence",
        "hi": "खबर और प्रमाण"
      }
    },
    {
      "id": "safety",
      "labels": {
        "en": "Investor safety",
        "hi": "निवेशक सुरक्षा"
      }
    }
  ],
  "lessons": [
    {
      "id": "what-a-share-means",
      "order": 1,
      "topic": "basics",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: securities and investing",
          "url": "https://investor.sebi.gov.in/securities-howtoinvest.html"
        }
      ],
      "translations": {
        "en": {
          "title": "What owning a share means",
          "summary": "A share represents a small ownership interest in a company. Its market price can change.",
          "keyPoints": [
            "Price and business value are different questions.",
            "A dividend is not promised income."
          ],
          "example": "Illustration: 10 shares at ₹100 have a market value of ₹1,000 before costs.",
          "caution": "A familiar company is not risk-free.",
          "quiz": {
            "question": "What does a share represent?",
            "options": [
              "A fixed deposit",
              "Part ownership of a company",
              "A guaranteed payment"
            ],
            "correctIndex": 1,
            "explanation": "A share is an ownership interest with uncertain price and income."
          }
        },
        "hi": {
          "title": "शेयर रखने का अर्थ",
          "summary": "शेयर किसी कंपनी में छोटी हिस्सेदारी है। उसका बाज़ार भाव बदल सकता है।",
          "keyPoints": [
            "भाव और कारोबार का मूल्य अलग प्रश्न हैं।",
            "लाभांश तय आय का वादा नहीं है।"
          ],
          "example": "उदाहरण: ₹100 के 10 शेयरों का मूल्य खर्चों से पहले ₹1,000 है।",
          "caution": "जानी-पहचानी कंपनी भी जोखिम से मुक्त नहीं है।",
          "quiz": {
            "question": "शेयर क्या दर्शाता है?",
            "options": [
              "तय जमा",
              "कंपनी में हिस्सेदारी",
              "पक्का भुगतान"
            ],
            "correctIndex": 1,
            "explanation": "शेयर हिस्सेदारी है; भाव और आय निश्चित नहीं हैं।"
          }
        }
      }
    },
    {
      "id": "exchanges-and-indices",
      "order": 2,
      "topic": "basics",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: securities and investing",
          "url": "https://investor.sebi.gov.in/securities-howtoinvest.html"
        },
        {
          "title": "NISM: investor education",
          "url": "https://www.nism.ac.in/investor-education-content/"
        }
      ],
      "translations": {
        "en": {
          "title": "Exchanges, symbols and indices",
          "summary": "An exchange organizes trading. A stock symbol identifies a security; an index measures a selected basket.",
          "keyPoints": [
            "NSE and BSE are exchanges.",
            "Index members need not move together."
          ],
          "example": "Illustration: an index can rise while one member falls.",
          "caution": "Check the exchange and security name before reading a chart.",
          "quiz": {
            "question": "If an index rises, what is known?",
            "options": [
              "Every member rose",
              "Every company earned more",
              "The basket measure rose"
            ],
            "correctIndex": 2,
            "explanation": "An index summarizes a basket, not every member separately."
          }
        },
        "hi": {
          "title": "एक्सचेंज, संकेत और सूचकांक",
          "summary": "एक्सचेंज कारोबार का मंच है। संकेत प्रतिभूति की पहचान है; सूचकांक चुने समूह का माप है।",
          "keyPoints": [
            "NSE और BSE एक्सचेंज हैं।",
            "समूह के सभी शेयर एक साथ नहीं चलते।"
          ],
          "example": "उदाहरण: सूचकांक बढ़ सकता है जबकि एक सदस्य गिरता हो।",
          "caution": "चार्ट से पहले एक्सचेंज और प्रतिभूति का नाम जाँचें।",
          "quiz": {
            "question": "सूचकांक बढ़े तो क्या निश्चित है?",
            "options": [
              "हर सदस्य बढ़ा",
              "हर कंपनी का लाभ बढ़ा",
              "समूह का माप बढ़ा"
            ],
            "correctIndex": 2,
            "explanation": "सूचकांक समूह का सार है; हर सदस्य का अलग परिणाम नहीं।"
          }
        }
      }
    },
    {
      "id": "goals-risk-and-liquidity",
      "order": 3,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "NISM: managing investment risks",
          "url": "https://www.nism.ac.in/investor-educations/how-to-manage-investment-risks/"
        },
        {
          "title": "SEBI: factors to consider before investing",
          "url": "https://investor.sebi.gov.in/investment-thingsbeforeinv.html"
        }
      ],
      "translations": {
        "en": {
          "title": "Goals, risk and liquidity",
          "summary": "A goal gives money a purpose and time horizon. Liquidity is the ease of selling at a reasonable price.",
          "keyPoints": [
            "Possible loss is part of risk.",
            "Willingness to take risk differs from ability to bear loss."
          ],
          "example": "Illustration: next month’s essential bill and a distant goal have different deadlines.",
          "caution": "A high past return does not make a product suitable for everyone.",
          "quiz": {
            "question": "What is liquidity?",
            "options": [
              "Ease of selling",
              "A promised return",
              "A chart signal"
            ],
            "correctIndex": 0,
            "explanation": "Liquidity concerns access to money, not a guaranteed return."
          }
        },
        "hi": {
          "title": "लक्ष्य, जोखिम और तरलता",
          "summary": "लक्ष्य पैसे का उद्देश्य और समय तय करता है। तरलता उचित भाव पर आसानी से बेच पाने की सुविधा है।",
          "keyPoints": [
            "जोखिम में नुकसान की संभावना है।",
            "जोखिम की इच्छा और नुकसान सहने की क्षमता अलग हैं।"
          ],
          "example": "उदाहरण: अगले महीने का ज़रूरी बिल और दूर का लक्ष्य अलग समय माँगते हैं।",
          "caution": "पिछला ऊँचा प्रतिफल सबके लिए उपयुक्त होने का प्रमाण नहीं है।",
          "quiz": {
            "question": "तरलता क्या है?",
            "options": [
              "आसानी से बेच पाना",
              "पक्का प्रतिफल",
              "चार्ट संकेत"
            ],
            "correctIndex": 0,
            "explanation": "तरलता पैसे तक पहुँच की सुविधा है, प्रतिफल की गारंटी नहीं।"
          }
        }
      }
    },
    {
      "id": "accounts-and-kyc",
      "order": 4,
      "topic": "basics",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: accounts needed to invest",
          "url": "https://investor.sebi.gov.in/securities-trading.html"
        },
        {
          "title": "SEBI: investor charter",
          "url": "https://investor.sebi.gov.in/Investor-charter.html"
        }
      ],
      "translations": {
        "en": {
          "title": "Demat, trading account and KYC",
          "summary": "Demat holds electronic securities. A trading account places trades through a broker; a bank account handles payments.",
          "keyPoints": [
            "Check intermediary registration.",
            "Read permissions and account documents."
          ],
          "example": "Illustration: buying a share and holding it use different account functions.",
          "caution": "Never share passwords or one-time codes.",
          "quiz": {
            "question": "Which account holds electronic shares?",
            "options": [
              "Email",
              "Demat",
              "News subscription"
            ],
            "correctIndex": 1,
            "explanation": "Demat records holdings; trading and banking have different roles."
          }
        },
        "hi": {
          "title": "डीमैट, ट्रेडिंग खाता और KYC",
          "summary": "डीमैट में इलेक्ट्रॉनिक प्रतिभूतियाँ रहती हैं। ट्रेडिंग खाते से ब्रोकर के माध्यम से सौदे होते हैं; बैंक भुगतान संभालता है।",
          "keyPoints": [
            "मध्यस्थ का पंजीकरण जाँचें।",
            "अनुमति और खाते के दस्तावेज़ पढ़ें।"
          ],
          "example": "उदाहरण: शेयर खरीदना और रखना खातों के अलग काम हैं।",
          "caution": "पासवर्ड या एक बार वाला कोड कभी साझा न करें।",
          "quiz": {
            "question": "इलेक्ट्रॉनिक शेयर कहाँ रहते हैं?",
            "options": [
              "ईमेल",
              "डीमैट",
              "समाचार सदस्यता"
            ],
            "correctIndex": 1,
            "explanation": "डीमैट होल्डिंग दर्ज करता है; ट्रेडिंग और बैंक की भूमिकाएँ अलग हैं।"
          }
        }
      }
    },
    {
      "id": "market-and-limit-orders",
      "order": 5,
      "topic": "basics",
      "minutes": 3,
      "sources": [
        {
          "title": "NSE: trading system and order types",
          "url": "https://www.nseindia.com/static/products-services/equity-market-trading-system"
        }
      ],
      "translations": {
        "en": {
          "title": "Market and limit orders",
          "summary": "A market order seeks available prices. A limit order sets a price boundary but may stay unfilled.",
          "keyPoints": [
            "The displayed quote is not a promised fill.",
            "An order can fill partly."
          ],
          "example": "Illustration: a ₹100 buy limit does not allow a purchase above ₹100.",
          "caution": "Available order types vary by segment and broker.",
          "quiz": {
            "question": "What does a buy limit primarily control?",
            "options": [
              "Profit",
              "Company earnings",
              "Maximum purchase price"
            ],
            "correctIndex": 2,
            "explanation": "It controls price, not execution or profit."
          }
        },
        "hi": {
          "title": "मार्केट और लिमिट ऑर्डर",
          "summary": "मार्केट ऑर्डर उपलब्ध भाव पर सौदा खोजता है। लिमिट भाव की सीमा रखता है, पर पूरा होना निश्चित नहीं है।",
          "keyPoints": [
            "दिखता भाव मिलने वाले भाव का वादा नहीं।",
            "ऑर्डर आंशिक रूप से पूरा हो सकता है।"
          ],
          "example": "उदाहरण: ₹100 का खरीद लिमिट उससे ऊँची खरीद नहीं करने देता।",
          "caution": "ऑर्डर प्रकार बाज़ार खंड और ब्रोकर से बदलते हैं।",
          "quiz": {
            "question": "खरीद लिमिट मुख्यतः क्या तय करता है?",
            "options": [
              "लाभ",
              "कंपनी की कमाई",
              "खरीद का अधिकतम भाव"
            ],
            "correctIndex": 2,
            "explanation": "यह भाव की सीमा तय करता है, सौदा या लाभ नहीं।"
          }
        }
      }
    },
    {
      "id": "stop-orders-and-slippage",
      "order": 6,
      "topic": "basics",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: trading risk disclosures",
          "url": "https://www.sebi.gov.in/sebi_data/attachdocs/jun-2025/1750158789381.pdf"
        }
      ],
      "translations": {
        "en": {
          "title": "Stops, gaps and slippage",
          "summary": "A stop trigger activates an order. Its eventual fill can differ from the trigger or expected price.",
          "keyPoints": [
            "A stop-market can receive a worse price.",
            "A stop-limit may remain unfilled."
          ],
          "example": "Illustration: a ₹95 trigger does not promise a ₹95 exit.",
          "caution": "A stop cannot guarantee the maximum loss.",
          "quiz": {
            "question": "Is a ₹95 trigger a guaranteed ₹95 fill?",
            "options": [
              "No",
              "Always",
              "When the candle is green"
            ],
            "correctIndex": 0,
            "explanation": "Triggering and execution are separate events."
          }
        },
        "hi": {
          "title": "स्टॉप, भाव का अंतर और स्लिपेज",
          "summary": "स्टॉप की शर्त ऑर्डर सक्रिय करती है। असली सौदे का भाव ट्रिगर या उम्मीद से अलग हो सकता है।",
          "keyPoints": [
            "स्टॉप-मार्केट में कम अनुकूल भाव मिल सकता है।",
            "स्टॉप-लिमिट अधूरा रह सकता है।"
          ],
          "example": "उदाहरण: ₹95 का ट्रिगर ठीक ₹95 पर निकलने का वादा नहीं है।",
          "caution": "स्टॉप अधिकतम नुकसान की गारंटी नहीं देता।",
          "quiz": {
            "question": "क्या ₹95 ट्रिगर उसी भाव की गारंटी है?",
            "options": [
              "नहीं",
              "हमेशा",
              "मोमबत्ती हरी हो तो"
            ],
            "correctIndex": 0,
            "explanation": "ट्रिगर और सौदा पूरा होना अलग घटनाएँ हैं।"
          }
        }
      }
    },
    {
      "id": "delivery-intraday-settlement",
      "order": 7,
      "topic": "basics",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: trading risk disclosures",
          "url": "https://www.sebi.gov.in/sebi_data/attachdocs/jun-2025/1750158789381.pdf"
        },
        {
          "title": "SEBI: accounts needed to invest",
          "url": "https://investor.sebi.gov.in/securities-trading.html"
        }
      ],
      "translations": {
        "en": {
          "title": "Delivery, intraday and settlement",
          "summary": "Holding beyond the session differs from an intraday position. Settlement completes the applicable exchange of securities and money.",
          "keyPoints": [
            "A filled order and completed settlement differ.",
            "Read product cut-offs and square-off rules."
          ],
          "example": "Illustration: filled does not mean every account step is complete.",
          "caution": "Check current exchange and broker rules; cycles can change.",
          "quiz": {
            "question": "A filled order tells you what?",
            "options": [
              "All obligations vanished",
              "A trade occurred",
              "No loss is possible"
            ],
            "correctIndex": 1,
            "explanation": "Execution records a trade; settlement may still follow."
          }
        },
        "hi": {
          "title": "डिलीवरी, इंट्राडे और निपटान",
          "summary": "सत्र के बाद रखी होल्डिंग और उसी दिन की पोज़िशन अलग हैं। निपटान में पैसे और प्रतिभूति का लागू आदान-प्रदान पूरा होता है।",
          "keyPoints": [
            "पूरा ऑर्डर और पूरा निपटान अलग हैं।",
            "कट-ऑफ और स्क्वायर-ऑफ नियम पढ़ें।"
          ],
          "example": "उदाहरण: ऑर्डर पूरा दिखना खाते के सभी चरण पूरे होना नहीं है।",
          "caution": "वर्तमान एक्सचेंज और ब्रोकर नियम जाँचें; अवधि बदल सकती है।",
          "quiz": {
            "question": "ऑर्डर पूरा हुआ तो क्या पता चलता है?",
            "options": [
              "सभी दायित्व खत्म",
              "सौदा हुआ",
              "नुकसान असंभव"
            ],
            "correctIndex": 1,
            "explanation": "सौदा दर्ज होता है; निपटान उसके बाद भी हो सकता है।"
          }
        }
      }
    },
    {
      "id": "costs-charges-and-tax",
      "order": 8,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: investor reference booklet",
          "url": "https://investor.sebi.gov.in/pdf/reference-material/languages/english/SM%20Booklet_English_SEBI%20-%20Final_8ap%202022_low.pdf"
        }
      ],
      "translations": {
        "en": {
          "title": "Costs, charges and tax",
          "summary": "Net return reflects costs. Brokerage, charges and taxes depend on the transaction and applicable rules.",
          "keyPoints": [
            "Read the tariff and contract note.",
            "Compare returns on the same cost basis."
          ],
          "example": "Illustration: ₹200 gross gain minus ₹60 costs leaves ₹140 before other obligations.",
          "caution": "No current tax rate or personal tax advice is given here.",
          "quiz": {
            "question": "Why can gross profit mislead?",
            "options": [
              "It includes all personal taxes",
              "It guarantees withdrawal",
              "Costs reduce the retained amount"
            ],
            "correctIndex": 2,
            "explanation": "A correct price view can still produce a poor net result."
          }
        },
        "hi": {
          "title": "खर्च, शुल्क और कर",
          "summary": "शुद्ध प्रतिफल में खर्च का असर शामिल है। ब्रोकरेज, शुल्क और कर सौदे और लागू नियमों पर निर्भर हैं।",
          "keyPoints": [
            "शुल्क सूची और कॉन्ट्रैक्ट नोट पढ़ें।",
            "एक ही खर्च आधार पर तुलना करें।"
          ],
          "example": "उदाहरण: ₹200 सकल लाभ में ₹60 खर्च घटाने पर अन्य दायित्वों से पहले ₹140 बचते हैं।",
          "caution": "यहाँ वर्तमान कर दर या निजी कर सलाह नहीं दी गई है।",
          "quiz": {
            "question": "सकल लाभ भ्रामक क्यों हो सकता है?",
            "options": [
              "सभी निजी कर शामिल हैं",
              "निकासी की गारंटी है",
              "खर्च बची रकम घटाते हैं"
            ],
            "correctIndex": 2,
            "explanation": "भाव का अनुमान सही होने पर भी शुद्ध परिणाम कमजोर हो सकता है।"
          }
        }
      }
    },
    {
      "id": "mutual-funds-and-etfs",
      "order": 9,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: mutual fund investor questions",
          "url": "https://www.sebi.gov.in/sebi_data/faqfiles/apr-2023/1682683491126.pdf"
        }
      ],
      "translations": {
        "en": {
          "title": "Mutual funds and ETFs",
          "summary": "A fund pools investors’ money under a stated investment objective. ETF units trade on an exchange.",
          "keyPoints": [
            "Read the objective, holdings and risks.",
            "Fund costs and traded prices matter."
          ],
          "example": "Illustration: buying one fund may expose you to many securities, not one company.",
          "caution": "A fund is not automatically diversified enough for your own situation.",
          "quiz": {
            "question": "What should you check before choosing a fund?",
            "options": [
              "Only its recent winner rank",
              "Objective, holdings, costs and risks",
              "Only its logo"
            ],
            "correctIndex": 1,
            "explanation": "The portfolio and its terms matter more than branding or recent rank."
          }
        },
        "hi": {
          "title": "म्यूचुअल फंड और ETF",
          "summary": "फंड तय निवेश उद्देश्य के तहत निवेशकों का पैसा एकत्र करता है। ETF की इकाइयाँ एक्सचेंज पर खरीदी-बेची जाती हैं।",
          "keyPoints": [
            "उद्देश्य, होल्डिंग और जोखिम पढ़ें।",
            "खर्च और कारोबार का भाव महत्त्वपूर्ण हैं।"
          ],
          "example": "उदाहरण: एक फंड खरीदने से कई प्रतिभूतियों में हिस्सा मिल सकता है, सिर्फ एक कंपनी में नहीं।",
          "caution": "आपकी परिस्थिति के लिए हर फंड पर्याप्त विविध नहीं होता।",
          "quiz": {
            "question": "फंड चुनने से पहले क्या जाँचें?",
            "options": [
              "सिर्फ हाल की रैंक",
              "उद्देश्य, होल्डिंग, खर्च और जोखिम",
              "सिर्फ लोगो"
            ],
            "correctIndex": 1,
            "explanation": "पोर्टफोलियो और शर्तें नाम या हाल की रैंक से अधिक महत्त्वपूर्ण हैं।"
          }
        }
      }
    },
    {
      "id": "sip-is-a-method",
      "order": 10,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "NSE: systematic investment plans",
          "url": "https://www.nseindia.com/static/products-services/nmf-systematic-investment-plan"
        }
      ],
      "translations": {
        "en": {
          "title": "SIP is a method, not a return promise",
          "summary": "A systematic investment plan schedules investments at regular intervals. The selected fund still carries its own risks.",
          "keyPoints": [
            "Contribution timing and fund selection are separate decisions.",
            "Regular investing does not prevent loss."
          ],
          "example": "Illustration: a fixed hypothetical monthly amount buys different unit quantities as prices change.",
          "caution": "Do not confuse discipline with a guaranteed result.",
          "quiz": {
            "question": "What does a SIP specify?",
            "options": [
              "A guaranteed return",
              "A guaranteed exit price",
              "An investment schedule"
            ],
            "correctIndex": 2,
            "explanation": "A SIP schedules contributions; it does not fix the investment outcome."
          }
        },
        "hi": {
          "title": "SIP तरीका है, प्रतिफल का वादा नहीं",
          "summary": "व्यवस्थित निवेश योजना नियमित अंतराल पर निवेश तय करती है। चुने फंड का अपना जोखिम बना रहता है।",
          "keyPoints": [
            "निवेश का समय और फंड चुनना अलग निर्णय हैं।",
            "नियमित निवेश नुकसान को नहीं रोकता।"
          ],
          "example": "उदाहरण: एक तय काल्पनिक मासिक रकम बदलते भाव पर अलग संख्या में इकाइयाँ खरीदती है।",
          "caution": "अनुशासन को पक्के नतीजे की गारंटी न समझें।",
          "quiz": {
            "question": "SIP क्या तय करती है?",
            "options": [
              "पक्का प्रतिफल",
              "पक्का निकासी भाव",
              "निवेश की समय-सारणी"
            ],
            "correctIndex": 2,
            "explanation": "SIP योगदान का समय तय करती है, निवेश का नतीजा नहीं।"
          }
        }
      }
    },
    {
      "id": "diversification-and-overlap",
      "order": 11,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "NISM: managing investment risks",
          "url": "https://www.nism.ac.in/investor-educations/how-to-manage-investment-risks/"
        },
        {
          "title": "SEBI: factors to consider before investing",
          "url": "https://investor.sebi.gov.in/investment-thingsbeforeinv.html"
        }
      ],
      "translations": {
        "en": {
          "title": "Diversification and hidden overlap",
          "summary": "Different investments can reduce dependence on a single holding. Many names can still hide similar exposures.",
          "keyPoints": [
            "Compare sector and company overlap.",
            "Market-wide risk can remain."
          ],
          "example": "Illustration: three funds holding the same large companies may overlap heavily.",
          "caution": "Counting holdings alone does not measure diversification.",
          "quiz": {
            "question": "Which question reveals overlap?",
            "options": [
              "Do these holdings share the same exposures?",
              "Are their names different?",
              "Do their apps look different?"
            ],
            "correctIndex": 0,
            "explanation": "Underlying exposures matter more than the number of names."
          }
        },
        "hi": {
          "title": "विविधीकरण और छिपा दोहराव",
          "summary": "अलग निवेश एक होल्डिंग पर निर्भरता घटा सकते हैं। कई नामों के पीछे समान जोखिम भी छिप सकता है।",
          "keyPoints": [
            "क्षेत्र और कंपनी का दोहराव जाँचें।",
            "पूरे बाज़ार का जोखिम बना रह सकता है।"
          ],
          "example": "उदाहरण: समान बड़ी कंपनियाँ रखने वाले तीन फंडों में बहुत दोहराव हो सकता है।",
          "caution": "केवल होल्डिंग गिनना विविधीकरण का माप नहीं है।",
          "quiz": {
            "question": "दोहराव किस प्रश्न से पता चलेगा?",
            "options": [
              "क्या जोखिम और होल्डिंग समान हैं?",
              "क्या नाम अलग हैं?",
              "क्या ऐप अलग दिखते हैं?"
            ],
            "correctIndex": 0,
            "explanation": "असली होल्डिंग और जोखिम नामों की संख्या से अधिक महत्त्वपूर्ण हैं।"
          }
        }
      }
    },
    {
      "id": "read-company-financials",
      "order": 12,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "NISM: financial statements education",
          "url": "https://www.nism.ac.in/investor-education-videos"
        }
      ],
      "translations": {
        "en": {
          "title": "Read the company, not only its chart",
          "summary": "Revenue, profit, cash flow and debt describe different parts of a business. A price chart cannot replace company disclosures.",
          "keyPoints": [
            "Compare like periods and accounting measures.",
            "Separate recurring performance from one-off items."
          ],
          "example": "Illustration: profit may rise while cash generation weakens; investigate the difference.",
          "caution": "A single ratio or quarter is not a complete valuation.",
          "quiz": {
            "question": "What complements a price chart?",
            "options": [
              "A colourful logo",
              "Financial statements and disclosures",
              "An anonymous target price"
            ],
            "correctIndex": 1,
            "explanation": "Company reports supply business information that a price chart does not contain."
          }
        },
        "hi": {
          "title": "सिर्फ चार्ट नहीं, कंपनी भी पढ़ें",
          "summary": "राजस्व, लाभ, नकदी प्रवाह और कर्ज कारोबार के अलग पहलू हैं। चार्ट कंपनी के खुलासों की जगह नहीं ले सकता।",
          "keyPoints": [
            "एक जैसी अवधि और माप की तुलना करें।",
            "नियमित कामगिरी को एकमुश्त मदों से अलग करें।"
          ],
          "example": "उदाहरण: लाभ बढ़ते समय नकदी बनना कमजोर हो सकता है; अंतर का कारण जाँचें।",
          "caution": "एक अनुपात या तिमाही पूरा मूल्यांकन नहीं है।",
          "quiz": {
            "question": "भाव के चार्ट के साथ क्या पढ़ें?",
            "options": [
              "रंगीन लोगो",
              "वित्तीय विवरण और खुलासे",
              "अनजान व्यक्ति का लक्ष्य भाव"
            ],
            "correctIndex": 1,
            "explanation": "कंपनी की रिपोर्ट कारोबार की वह जानकारी देती है जो चार्ट में नहीं होती।"
          }
        }
      }
    },
    {
      "id": "candles-and-timeframes",
      "order": 13,
      "topic": "charts",
      "minutes": 3,
      "sources": [
        {
          "title": "NISM: technical analysis learning outline",
          "url": "https://www.nism.ac.in/test-objectives-research-analyst-w-e-f-january-20-2026"
        }
      ],
      "translations": {
        "en": {
          "title": "Candles and timeframes",
          "summary": "Each candle summarizes open, high, low and close for its interval. Its body and wicks show different parts of that range.",
          "keyPoints": [
            "Five minutes and one day describe different windows.",
            "An unfinished candle can change before closing."
          ],
          "example": "Illustration: a daily green candle can contain several falling intraday candles.",
          "caution": "A candle colour alone is not a buy or sell instruction.",
          "quiz": {
            "question": "What does one candle summarize?",
            "options": [
              "Four price values for an interval",
              "A guaranteed next price",
              "Every investor’s intention"
            ],
            "correctIndex": 0,
            "explanation": "OHLC summarizes an interval; it does not reveal intentions or the future."
          }
        },
        "hi": {
          "title": "मोमबत्तियाँ और समय-अंतराल",
          "summary": "हर कैंडल अपने समय का खुला, ऊँचा, नीचा और बंद भाव बताती है। बॉडी और बत्तियाँ उस दायरे के अलग भाग हैं।",
          "keyPoints": [
            "पाँच मिनट और एक दिन अलग समय हैं।",
            "अधूरी कैंडल बंद होने से पहले बदल सकती है।"
          ],
          "example": "उदाहरण: हरी दैनिक कैंडल में कई गिरती इंट्राडे कैंडल हो सकती हैं।",
          "caution": "सिर्फ रंग खरीदने या बेचने का निर्देश नहीं है।",
          "quiz": {
            "question": "एक कैंडल क्या बताती है?",
            "options": [
              "एक अंतराल के चार भाव",
              "पक्का अगला भाव",
              "हर निवेशक का इरादा"
            ],
            "correctIndex": 0,
            "explanation": "OHLC समय-अंतराल का सार है, लोगों का इरादा या भविष्य नहीं।"
          }
        }
      }
    },
    {
      "id": "candle-combinations-and-context",
      "order": 14,
      "topic": "charts",
      "minutes": 3,
      "sources": [
        {
          "title": "NISM: technical analysis learning outline",
          "url": "https://www.nism.ac.in/test-objectives-research-analyst-w-e-f-january-20-2026"
        }
      ],
      "translations": {
        "en": {
          "title": "Read candle combinations in context",
          "summary": "Patterns compare bodies, wicks and their sequence. The preceding trend and location help interpret the same shape.",
          "keyPoints": [
            "Engulfing and harami compare more than one candle.",
            "A reversal shape can be followed by a pause or failure."
          ],
          "example": "Illustration: a long lower wick after a decline is different context from the same shape after a rally.",
          "caution": "Pattern detection is not a measured probability of profit.",
          "quiz": {
            "question": "What should follow a shape label?",
            "options": [
              "A guaranteed order",
              "An automatic price target",
              "A check of context and later evidence"
            ],
            "correctIndex": 2,
            "explanation": "The label describes a shape; context and follow-through remain separate checks."
          }
        },
        "hi": {
          "title": "कैंडल का मेल और संदर्भ",
          "summary": "पैटर्न बॉडी, बत्ती और क्रम की तुलना करते हैं। पिछली चाल और जगह समान आकार का अर्थ समझने में मदद करते हैं।",
          "keyPoints": [
            "एंगुल्फिंग और हरामी कई कैंडल देखते हैं।",
            "उलटाव का आकार ठहराव या विफलता भी दे सकता है।"
          ],
          "example": "उदाहरण: गिरावट के बाद लंबी निचली बत्ती का संदर्भ तेज़ी के बाद उसी आकार से अलग है।",
          "caution": "पैटर्न की पहचान लाभ की मापी हुई संभावना नहीं है।",
          "quiz": {
            "question": "आकार का नाम मिलने के बाद क्या करें?",
            "options": [
              "पक्का ऑर्डर",
              "अपने आप लक्ष्य भाव",
              "संदर्भ और बाद के प्रमाण जाँचें"
            ],
            "correctIndex": 2,
            "explanation": "नाम आकार बताता है; संदर्भ और आगे की पुष्टि अलग जाँच हैं।"
          }
        }
      }
    },
    {
      "id": "support-resistance-and-breaks",
      "order": 15,
      "topic": "charts",
      "minutes": 3,
      "sources": [
        {
          "title": "NISM: technical analysis learning outline",
          "url": "https://www.nism.ac.in/test-objectives-research-analyst-w-e-f-january-20-2026"
        }
      ],
      "translations": {
        "en": {
          "title": "Support, resistance and failed breaks",
          "summary": "Support and resistance mark areas of earlier price interaction. They are zones to observe, not barriers that must hold.",
          "keyPoints": [
            "A break and a later retest are different events.",
            "Use levels known at the time, not drawn with future knowledge."
          ],
          "example": "Illustration: price can cross an old low and then recover above it.",
          "caution": "A level is not a guaranteed entry, stop or target.",
          "quiz": {
            "question": "Must a support zone always hold?",
            "options": [
              "Yes",
              "No",
              "Only if labelled by software"
            ],
            "correctIndex": 1,
            "explanation": "Zones can fail; their usefulness requires context and honest timing."
          }
        },
        "hi": {
          "title": "समर्थन, प्रतिरोध और असफल ब्रेक",
          "summary": "समर्थन और प्रतिरोध पहले की भाव-गतिविधि के क्षेत्र हैं। ये देखने की जगह हैं, अटूट दीवारें नहीं।",
          "keyPoints": [
            "ब्रेक और बाद में दोबारा जाँच अलग घटनाएँ हैं।",
            "उस समय ज्ञात स्तर लें, भविष्य देखकर बनाए स्तर नहीं।"
          ],
          "example": "उदाहरण: भाव पुराने निचले स्तर के नीचे जाकर फिर ऊपर आ सकता है।",
          "caution": "स्तर पक्की एंट्री, स्टॉप या लक्ष्य नहीं है।",
          "quiz": {
            "question": "क्या समर्थन हमेशा टिकेगा?",
            "options": [
              "हाँ",
              "नहीं",
              "सॉफ्टवेयर नाम दे तो"
            ],
            "correctIndex": 1,
            "explanation": "क्षेत्र टूट सकते हैं; संदर्भ और सही समय की जानकारी ज़रूरी है।"
          }
        }
      }
    },
    {
      "id": "supertrend-20-2",
      "order": 16,
      "topic": "charts",
      "minutes": 3,
      "sources": [
        {
          "title": "TradingView: Supertrend definition",
          "url": "https://www.tradingview.com/support/solutions/43000634738-supertrend/"
        }
      ],
      "translations": {
        "en": {
          "title": "Supertrend 20 / 2",
          "summary": "Supertrend combines price and ATR-based volatility bands. This workspace uses a 20-bar ATR lookback and multiplier 2.",
          "keyPoints": [
            "Green denotes bullish direction; red denotes bearish direction.",
            "The settings are a reference, not a proven optimum."
          ],
          "example": "Illustration: inspect four preceding candles plus the flip candle when a direction changes.",
          "caution": "A forming-candle flip can disappear; a closed flip can still fail.",
          "quiz": {
            "question": "Does a green Supertrend guarantee a rising next candle?",
            "options": [
              "Yes",
              "Only on daily charts",
              "No"
            ],
            "correctIndex": 2,
            "explanation": "It describes an indicator state, not a guaranteed future outcome."
          }
        },
        "hi": {
          "title": "सुपरट्रेंड 20 / 2",
          "summary": "सुपरट्रेंड भाव और ATR आधारित उतार-चढ़ाव की पट्टियों से बनता है। यहाँ 20 बार का ATR और गुणक 2 उपयोग होता है।",
          "keyPoints": [
            "हरा तेजी और लाल मंदी की दिशा है।",
            "ये संदर्भ सेटिंग हैं, सिद्ध सर्वोत्तम विकल्प नहीं।"
          ],
          "example": "उदाहरण: दिशा बदले तो बदलाव वाली कैंडल और उससे पहले की चार कैंडल देखें।",
          "caution": "बनती कैंडल का फ्लिप मिट सकता है; बंद फ्लिप भी विफल हो सकता है।",
          "quiz": {
            "question": "हरा सुपरट्रेंड अगली कैंडल बढ़ने की गारंटी है?",
            "options": [
              "हाँ",
              "सिर्फ दैनिक चार्ट में",
              "नहीं"
            ],
            "correctIndex": 2,
            "explanation": "यह संकेतक की स्थिति है, भविष्य के नतीजे की गारंटी नहीं।"
          }
        }
      }
    },
    {
      "id": "moving-averages-and-macd",
      "order": 17,
      "topic": "charts",
      "minutes": 3,
      "sources": [
        {
          "title": "TradingView: MACD definition",
          "url": "https://www.tradingview.com/support/solutions/43000502344-moving-average-convergence-divergence-macd-indicator/"
        }
      ],
      "translations": {
        "en": {
          "title": "Moving averages and MACD 12 / 26 / 9",
          "summary": "A moving average smooths past prices. MACD compares fast and slow averages; its histogram compares the MACD line with its signal.",
          "keyPoints": [
            "Here MACD uses 12 / 26 / 9 bar lengths.",
            "Bars mean the selected timeframe, not always days."
          ],
          "example": "Illustration: a rising histogram below zero can mean weakening downward momentum, not a confirmed reversal.",
          "caution": "Related indicators can reuse the same prices; they are not independent votes.",
          "quiz": {
            "question": "What does the MACD histogram compare?",
            "options": [
              "MACD and its signal",
              "Two companies’ profits",
              "Today’s and tomorrow’s actual prices"
            ],
            "correctIndex": 0,
            "explanation": "The histogram is the MACD line minus its signal line."
          }
        },
        "hi": {
          "title": "मूविंग एवरेज और MACD 12 / 26 / 9",
          "summary": "मूविंग एवरेज पिछले भावों को समतल करता है। MACD तेज़ और धीमे औसत का अंतर है; हिस्टोग्राम उसे सिग्नल से तुलना करता है।",
          "keyPoints": [
            "यहाँ अवधि 12 / 26 / 9 बार है।",
            "बार चुने समय-अंतराल के हैं, हमेशा दिन नहीं।"
          ],
          "example": "उदाहरण: शून्य से नीचे बढ़ता हिस्टोग्राम गिरावट की गति कमजोर होना दिखा सकता है, पक्का उलटाव नहीं।",
          "caution": "समान भावों से बने संकेतक स्वतंत्र वोट नहीं हैं।",
          "quiz": {
            "question": "MACD हिस्टोग्राम क्या तुलना करता है?",
            "options": [
              "MACD और उसका सिग्नल",
              "दो कंपनियों का लाभ",
              "आज और कल के असली भाव"
            ],
            "correctIndex": 0,
            "explanation": "हिस्टोग्राम MACD लाइन में से सिग्नल लाइन घटाने पर मिलता है।"
          }
        }
      }
    },
    {
      "id": "vwap-and-volume",
      "order": 18,
      "topic": "charts",
      "minutes": 3,
      "sources": [
        {
          "title": "TradingView: VWAP definition",
          "url": "https://www.tradingview.com/support/solutions/43000502018-volume-weighted-average-price-vwap/"
        },
        {
          "title": "TradingView: anchored VWAP",
          "url": "https://www.tradingview.com/support/solutions/43000669764-anchored-vwap-drawing-tool/"
        }
      ],
      "translations": {
        "en": {
          "title": "VWAP, volume and the chosen window",
          "summary": "VWAP is a volume-weighted price average. Its meaning depends on the start or window used.",
          "keyPoints": [
            "Session, rolling and event-anchored VWAP differ.",
            "Volume counts units traded, not the number of trades or their optimism."
          ],
          "example": "Illustration: rolling VWAP 20 uses a moving bar window; event VWAP begins at the chosen event.",
          "caution": "Do not invent volume for an index with unavailable or unsuitable volume data.",
          "quiz": {
            "question": "Can two VWAP values differ because of their windows?",
            "options": [
              "No",
              "Yes",
              "Only when one is a forecast"
            ],
            "correctIndex": 1,
            "explanation": "Different windows and anchors use different observations."
          }
        },
        "hi": {
          "title": "VWAP, मात्रा और समय की सीमा",
          "summary": "VWAP मात्रा से भारित औसत भाव है। उसका अर्थ चुनी शुरुआत या समय-सीमा पर निर्भर है।",
          "keyPoints": [
            "सत्र, रोलिंग और घटना से शुरू VWAP अलग हैं।",
            "मात्रा खरीदी-बेची इकाइयाँ गिनती है, सौदों की संख्या या उनका आशावाद नहीं।"
          ],
          "example": "उदाहरण: रोलिंग VWAP 20 चलती बार-सीमा लेता है; घटना वाला VWAP चुनी घटना से शुरू होता है।",
          "caution": "अनुपलब्ध या अनुपयुक्त सूचकांक मात्रा को गढ़ें नहीं।",
          "quiz": {
            "question": "क्या अलग समय-सीमा से दो VWAP अलग हो सकते हैं?",
            "options": [
              "नहीं",
              "हाँ",
              "सिर्फ जब एक अनुमान हो"
            ],
            "correctIndex": 1,
            "explanation": "अलग शुरुआत और सीमा अलग अवलोकन लेते हैं।"
          }
        }
      }
    },
    {
      "id": "position-size-and-loss",
      "order": 19,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "NISM: managing investment risks",
          "url": "https://www.nism.ac.in/investor-educations/how-to-manage-investment-risks/"
        },
        {
          "title": "SEBI: trading risk disclosures",
          "url": "https://www.sebi.gov.in/sebi_data/attachdocs/jun-2025/1750158789381.pdf"
        }
      ],
      "translations": {
        "en": {
          "title": "Position size changes the loss",
          "summary": "Quantity determines how much money a price move affects. A planned risk amount is an estimate, not a guaranteed cap.",
          "keyPoints": [
            "Combine quantity with adverse price distance.",
            "Allow for costs, gaps and other positions."
          ],
          "example": "Illustration: 20 hypothetical units moving ₹5 against you means ₹100 before costs.",
          "caution": "This arithmetic does not recommend a trade or a risk percentage.",
          "quiz": {
            "question": "What is 20 units multiplied by a ₹5 adverse move?",
            "options": [
              "₹5",
              "₹20",
              "₹100 before costs"
            ],
            "correctIndex": 2,
            "explanation": "Quantity times price change gives the gross monetary change."
          }
        },
        "hi": {
          "title": "पोज़िशन की मात्रा और नुकसान",
          "summary": "मात्रा तय करती है कि भाव का बदलाव कितने पैसे पर असर करेगा। नियोजित जोखिम एक अनुमान है, पक्की सीमा नहीं।",
          "keyPoints": [
            "मात्रा और प्रतिकूल भाव-अंतर साथ देखें।",
            "खर्च, अचानक अंतर और अन्य पोज़िशन भी जोड़ें।"
          ],
          "example": "उदाहरण: काल्पनिक 20 इकाइयाँ ₹5 विपरीत चलें तो खर्चों से पहले ₹100 का असर है।",
          "caution": "यह गणित सौदा या जोखिम का प्रतिशत सुझाता नहीं है।",
          "quiz": {
            "question": "20 इकाइयों में ₹5 प्रतिकूल बदलाव कितना है?",
            "options": [
              "₹5",
              "₹20",
              "खर्चों से पहले ₹100"
            ],
            "correctIndex": 2,
            "explanation": "मात्रा गुणा भाव-बदलाव से सकल रकम का बदलाव मिलता है।"
          }
        }
      }
    },
    {
      "id": "leverage-and-derivatives",
      "order": 20,
      "topic": "investing",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: understanding derivatives",
          "url": "https://investor.sebi.gov.in/understanding_derivatives.html"
        }
      ],
      "translations": {
        "en": {
          "title": "Leverage and derivatives need separate study",
          "summary": "Leverage creates exposure larger than the money initially committed. Derivative obligations depend on the contract and position.",
          "keyPoints": [
            "Small price moves can create large capital changes.",
            "Margin paid is not automatically the maximum possible loss."
          ],
          "example": "Illustration: exposure several times larger than capital magnifies the effect of a move in either direction.",
          "caution": "Understand payoff, margin, expiry and settlement before considering a leveraged product.",
          "quiz": {
            "question": "Does a small initial margin make a position low-risk?",
            "options": [
              "No",
              "Always",
              "Only if a tip says so"
            ],
            "correctIndex": 0,
            "explanation": "Small initial commitment can support a much larger exposure and obligation."
          }
        },
        "hi": {
          "title": "लीवरेज और डेरिवेटिव अलग से समझें",
          "summary": "लीवरेज शुरू में लगाई रकम से बड़ा एक्सपोज़र बनाता है। डेरिवेटिव की जिम्मेदारी अनुबंध और पोज़िशन पर निर्भर है।",
          "keyPoints": [
            "छोटा भाव-बदलाव पूँजी पर बड़ा असर कर सकता है।",
            "दिया मार्जिन हमेशा अधिकतम नुकसान नहीं है।"
          ],
          "example": "उदाहरण: पूँजी से कई गुना एक्सपोज़र दोनों दिशाओं की चाल का असर बढ़ाता है।",
          "caution": "उत्पाद लेने से पहले भुगतान-ढाँचा, मार्जिन, समाप्ति और निपटान समझें।",
          "quiz": {
            "question": "क्या छोटा शुरुआती मार्जिन कम जोखिम बताता है?",
            "options": [
              "नहीं",
              "हमेशा",
              "टिप कहे तो"
            ],
            "correctIndex": 0,
            "explanation": "छोटी शुरुआती रकम बड़े एक्सपोज़र और जिम्मेदारी को सहारा दे सकती है।"
          }
        }
      }
    },
    {
      "id": "news-tone-is-not-price-impact",
      "order": 21,
      "topic": "evidence",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: trading risk disclosures",
          "url": "https://www.sebi.gov.in/sebi_data/attachdocs/jun-2025/1750158789381.pdf"
        },
        {
          "title": "NISM: investor education",
          "url": "https://www.nism.ac.in/investor-education-content/"
        }
      ],
      "translations": {
        "en": {
          "title": "News tone is not price impact",
          "summary": "A report can concern several companies differently. Text sentiment describes language about an entity, not the next market price.",
          "keyPoints": [
            "Separate reported fact, opinion and missing detail.",
            "A familiar publisher or verified badge does not prove every claim."
          ],
          "example": "Illustration: a buyer and seller named in one deal headline need separate context.",
          "caution": "A positive score is not a probability of profit or a causal explanation.",
          "quiz": {
            "question": "What does a positive text score establish?",
            "options": [
              "The next price must rise",
              "Positive language under the classifier’s rules",
              "The report is independently verified"
            ],
            "correctIndex": 1,
            "explanation": "The score describes the supplied text; truth and price outcomes require separate evidence."
          }
        },
        "hi": {
          "title": "खबर का सेंटिमेंट और शेयर का भाव",
          "summary": "एक खबर अलग कंपनियों पर अलग तरह से बात कर सकती है। सेंटिमेंट किसी इकाई के बारे में भाषा बताता है, अगला भाव नहीं।",
          "keyPoints": [
            "तथ्य, राय और गायब जानकारी अलग करें।",
            "जाना प्रकाशक या सत्यापित बैज हर दावे का प्रमाण नहीं है।"
          ],
          "example": "उदाहरण: एक सौदे की खबर में खरीदार और विक्रेता का संदर्भ अलग देखना होगा।",
          "caution": "सकारात्मक स्कोर लाभ की संभावना या कारण का प्रमाण नहीं है।",
          "quiz": {
            "question": "सकारात्मक पाठ स्कोर क्या बताता है?",
            "options": [
              "अगला भाव बढ़ेगा",
              "मॉडल ने पाठ को सकारात्मक माना",
              "खबर स्वतंत्र रूप से सत्यापित है"
            ],
            "correctIndex": 1,
            "explanation": "यह मॉडल की पाठ पर राय है; सच्चाई और भाव का नतीजा अलग प्रमाण माँगते हैं।"
          }
        }
      }
    },
    {
      "id": "live-data-and-forming-candles",
      "order": 22,
      "topic": "evidence",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: trading risk disclosures",
          "url": "https://www.sebi.gov.in/sebi_data/attachdocs/jun-2025/1750158789381.pdf"
        }
      ],
      "translations": {
        "en": {
          "title": "Provider delivery, saved data and forming candles",
          "summary": "A connected screen can show an unchanged or old bar. Check the source time, receipt time, cache state and candle completion separately.",
          "keyPoints": [
            "A heartbeat proves transport, not a fresh price.",
            "An unclosed candle can revise its high, low and close."
          ],
          "example": "Illustration: a new connection message with yesterday’s source bar is not today’s price update.",
          "caution": "Missing data, holidays and failed refreshes must stay visible.",
          "quiz": {
            "question": "What proves a source bar advanced?",
            "options": [
              "A blinking light",
              "A new connection count",
              "A newer source-bar timestamp"
            ],
            "correctIndex": 2,
            "explanation": "Connection activity and source-data advancement are different observations."
          }
        },
        "hi": {
          "title": "प्रदाता से डेटा, सहेजा डेटा और बनती कैंडल",
          "summary": "जुड़ी स्क्रीन पर पुराना या अपरिवर्तित बार भी दिख सकता है। स्रोत समय, प्राप्ति समय, कैश और कैंडल पूरी होने की स्थिति अलग जाँचें।",
          "keyPoints": [
            "हार्टबीट कनेक्शन बताती है, ताज़ा भाव नहीं।",
            "अधूरी कैंडल के ऊँचे, नीचे और बंद भाव बदल सकते हैं।"
          ],
          "example": "उदाहरण: कल के बार के साथ नया कनेक्शन संदेश आज का भाव अपडेट नहीं है।",
          "caution": "गायब डेटा, छुट्टी और असफल अपडेट स्पष्ट रहने चाहिए।",
          "quiz": {
            "question": "स्रोत बार आगे बढ़ने का प्रमाण क्या है?",
            "options": [
              "टिमटिमाती बत्ती",
              "कनेक्शन की नई गिनती",
              "स्रोत बार का नया समय"
            ],
            "correctIndex": 2,
            "explanation": "कनेक्शन गतिविधि और स्रोत डेटा का आगे बढ़ना अलग बातें हैं।"
          }
        }
      }
    },
    {
      "id": "backtests-and-sample-size",
      "order": 23,
      "topic": "evidence",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: factors to consider before investing",
          "url": "https://investor.sebi.gov.in/investment-thingsbeforeinv.html"
        },
        {
          "title": "NISM: investor education",
          "url": "https://www.nism.ac.in/investor-education-content/"
        }
      ],
      "translations": {
        "en": {
          "title": "Backtests, sample size and honest comparisons",
          "summary": "A backtest applies stated rules to historical data. Results depend on entries, exits, costs, time ordering and the chosen sample.",
          "keyPoints": [
            "Do not let future data select a past signal.",
            "Report losses, sample counts and drawdown beside wins."
          ],
          "example": "Illustration: 3 wins from 4 cases are much less evidence than hundreds of unseen cases under the same rules.",
          "caution": "This workspace has not established a reliable trading edge or calibrated price probability.",
          "quiz": {
            "question": "What makes a historical comparison more honest?",
            "options": [
              "Unseen time-ordered data and realistic costs",
              "Keeping only winning examples",
              "Changing rules after viewing the result"
            ],
            "correctIndex": 0,
            "explanation": "Separate development from later evaluation, and keep failure cases."
          }
        },
        "hi": {
          "title": "बैकटेस्ट, नमूना और ईमानदार तुलना",
          "summary": "बैकटेस्ट पुराने डेटा पर तय नियम लगाता है। परिणाम एंट्री, निकासी, खर्च, समय-क्रम और चुने नमूने पर निर्भर हैं।",
          "keyPoints": [
            "भविष्य का डेटा पुराने संकेत को चुनने न दें।",
            "जीत के साथ नुकसान, संख्या और गिरावट भी दिखाएँ।"
          ],
          "example": "उदाहरण: चार में तीन जीत, समान नियमों के सैकड़ों अनदेखे मामलों से बहुत कम प्रमाण हैं।",
          "caution": "इस मंच ने भरोसेमंद ट्रेडिंग लाभ या भाव की कैलिब्रेटेड संभावना सिद्ध नहीं की है।",
          "quiz": {
            "question": "कौन-सी तुलना अधिक ईमानदार है?",
            "options": [
              "अनदेखा समय-क्रम डेटा और वास्तविक खर्च",
              "सिर्फ जीत वाले उदाहरण",
              "नतीजा देखकर नियम बदलना"
            ],
            "correctIndex": 0,
            "explanation": "विकास और आगे की जाँच अलग रखें तथा असफल मामले भी बचाएँ।"
          }
        }
      }
    },
    {
      "id": "safe-research-checklist",
      "order": 24,
      "topic": "safety",
      "minutes": 3,
      "sources": [
        {
          "title": "SEBI: spotting investment scams",
          "url": "https://investor.sebi.gov.in/spot-any-scam.html"
        },
        {
          "title": "SEBI: caution to investors",
          "url": "https://investor.sebi.gov.in/cautiontoinvestor.html"
        },
        {
          "title": "SEBI: investor charter",
          "url": "https://investor.sebi.gov.in/Investor-charter.html"
        }
      ],
      "translations": {
        "en": {
          "title": "A safe investor research checklist",
          "summary": "Start with the official source and your research question. Check identity, date, instrument, evidence and what remains uncertain before acting.",
          "keyPoints": [
            "Treat urgency and guaranteed-return pitches as warning signs.",
            "Use official contact channels; keep passwords and one-time codes private."
          ],
          "example": "Illustration: a message claiming daily guaranteed returns is a reason to investigate, not to send money.",
          "caution": "A copied logo, follower count or account badge is not enough to establish authority.",
          "quiz": {
            "question": "What is the safer response to an urgent guaranteed-return message?",
            "options": [
              "Share your one-time code",
              "Verify through official channels and avoid pressure",
              "Send money to reserve the offer"
            ],
            "correctIndex": 1,
            "explanation": "Independent checks and secure account practices matter more than urgency or branding."
          }
        },
        "hi": {
          "title": "सुरक्षित निवेश शोध की जाँच-सूची",
          "summary": "आधिकारिक स्रोत और अपने प्रश्न से शुरू करें। निर्णय से पहले पहचान, तारीख, साधन, प्रमाण और बाकी अनिश्चितता जाँचें।",
          "keyPoints": [
            "जल्दबाज़ी और पक्के प्रतिफल के दावे चेतावनी हैं।",
            "आधिकारिक संपर्क लें; पासवर्ड और एक बार के कोड गुप्त रखें।"
          ],
          "example": "उदाहरण: रोज़ पक्के लाभ का संदेश जाँच का कारण है, पैसे भेजने का नहीं।",
          "caution": "नकल का लोगो, फॉलोअर संख्या या बैज अधिकार का पर्याप्त प्रमाण नहीं है।",
          "quiz": {
            "question": "तुरंत पक्के लाभ वाले संदेश पर सुरक्षित कदम क्या है?",
            "options": [
              "एक बार का कोड दें",
              "आधिकारिक जाँच करें और दबाव से बचें",
              "ऑफर बचाने के लिए पैसा भेजें"
            ],
            "correctIndex": 1,
            "explanation": "स्वतंत्र जाँच और खाते की सुरक्षा, जल्दबाज़ी और नाम से अधिक महत्त्वपूर्ण हैं।"
          }
        }
      }
    }
  ]
};});
