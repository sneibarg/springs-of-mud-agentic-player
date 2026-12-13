(require '[clojure.data.json :as json]
         '[som.kb :as kb]
         '[som.km.engine :as engine]
         '[som.km.print :as printer])

(let [[library input] *command-line-args*
      _ (do (println "FRESHNESS_PROGRESS starting") (flush))
      started (engine/session)
      loaded (kb/load-lib (:kb started) (:query started) library :silent true)
      _ (do (println "FRESHNESS_PROGRESS loaded") (flush))
      payload (json/read-str (slurp input) :key-fn keyword)
      declared (engine/evaluate (str "(*" (:player payload) " has (instance-of (Som-Agentic-Player)))") loaded)
      session (atom declared)
      results (mapv (fn [scenario]
                      (println (str "FRESHNESS_PROGRESS " (:label scenario)))
                      (flush)
                      {:label (:label scenario)
                       :answers (mapv (fn [expression]
                                        (let [result (engine/evaluate (str "(in-situation *" (:player payload) " " expression ")") @session)]
                                          (when (:kb result) (reset! session result))
                                          {:ok (:ok result) :answer (printer/km-format (:value result)) :errors (:errors result) :text (:text result)}))
                                      (:expressions scenario))})
                    (:scenarios payload))]
  (println (str "FRESHNESS_RESULT " (json/write-str {:load-errors (:errors loaded) :results results}))))
