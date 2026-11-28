/*
 * Copyright (c) 2021, University of Washington
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright notice,
 *    this list of conditions and the following disclaimer in the documentation
 *    and/or other materials provided with the distribution.
 *
 * 3. Neither the name of the University of Washington nor the names of its
 *    contributors may be used to endorse or promote products derived from this
 *    software without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE UNIVERSITY OF WASHINGTON AND CONTRIBUTORS
 * “AS IS” AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED
 * TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
 * PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE UNIVERSITY OF WASHINGTON OR
 * CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
 * EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
 * PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS;
 * OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY,
 * WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR
 * OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF
 * ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
 */

#ifndef __field_map__
#define __field_map__

/******************************************************************************
 * INCLUDES
 ******************************************************************************/

#include "OsApi.h"
#include "LuaEngine.h"
#include "Dictionary.h"
#include "Field.h"
#include "EventLib.h"

#include <type_traits>

/******************************************************************************
 * CLASS
 ******************************************************************************/

template <class T>
class FieldMap: public Field
{
    public:

        /*--------------------------------------------------------------------
         * Typedefs
         *--------------------------------------------------------------------*/

        typedef struct {
            const char* name;
            T* field;
            const char* description;
        } init_entry_t;

        typedef struct {
            T* field;
            const char* description; // pre-allocated, never deleted
            bool free_on_delete;
        } entry_t;

         /*--------------------------------------------------------------------
         * Methods
         *--------------------------------------------------------------------*/

                        FieldMap    (void);
                        FieldMap    (const FieldMap<T>& other);
                        FieldMap    (std::initializer_list<init_entry_t> init_list);
        virtual         ~FieldMap   (void) override;

        bool            add         (const char* key, T* field, const char* description, bool free_on_delete=true);
        bool            find        (const char* key, T** data);

        void            clear       (void) override;
        long            length      (void) const override;

        FieldMap<T>&    operator=   (const FieldMap<T>& other);
        const T&        operator[]  (const char* key) const;

        string          toOpenApi   (const char* description) const override;

        string          toJson      (void) const override;
        int             toLua       (lua_State* L) const override;
        void            fromLua     (lua_State* L, int index) override;

        /*--------------------------------------------------------------------
         * Data
         *--------------------------------------------------------------------*/

        Dictionary<entry_t> fields;
};

/******************************************************************************
 * METHODS
 ******************************************************************************/

/*----------------------------------------------------------------------------
 * Constructor
 *----------------------------------------------------------------------------*/
template <class T>
FieldMap<T>::FieldMap():
    Field(MAP, getImpliedEncoding<T>())
{
}

/*----------------------------------------------------------------------------
 * Constructor - Copy
 *----------------------------------------------------------------------------*/
template <class T>
FieldMap<T>::FieldMap(const FieldMap<T>& other):
    Field(MAP, other.encoding),
    fields(other.fields)
{
}

/*----------------------------------------------------------------------------
 * Destructor
 *----------------------------------------------------------------------------*/
template <class T>
FieldMap<T>::FieldMap(std::initializer_list<init_entry_t> init_list):
    Field(MAP, getImpliedEncoding<T>())
{
    for(const init_entry_t& elem: init_list)
    {
        add(elem.name, elem.field, elem.description, false);
    }
};

/*----------------------------------------------------------------------------
 * Destructor
 *----------------------------------------------------------------------------*/
template <class T>
FieldMap<T>::~FieldMap(void)
{
    FieldMap<T>::clear();
}

/*----------------------------------------------------------------------------
 * add
 *----------------------------------------------------------------------------*/
template<class T>
bool FieldMap<T>::add(const char* key, T* field, const char* description, bool free_on_delete)
{
    entry_t entry = {
        .field = field,
        .description = description,
        .free_on_delete = free_on_delete
    };
    return fields.add(key, entry);
}

/*----------------------------------------------------------------------------
 * find
 *----------------------------------------------------------------------------*/
template<class T>
bool FieldMap<T>::find (const char* key, T** data)
{
    assert(data);
    entry_t entry = {
        .field = NULL,
        .description = NULL,
        .free_on_delete = false
    };
    if(fields.find(key, &entry))
    {
        *data = entry.field;
        return true;
    }
    else
    {
        return false;
    }
}

/*----------------------------------------------------------------------------
 * clear
 *----------------------------------------------------------------------------*/
template<class T>
void FieldMap<T>::clear(void)
{
    entry_t entry;
    const char* key = fields.first(&entry);
    while(key != NULL)
    {
        if(entry.free_on_delete)
        {
            delete entry.field;
            delete [] entry.description;
        }
        key = fields.next(&entry);
    }
    return fields.clear();
}

/*----------------------------------------------------------------------------
 * length
 *----------------------------------------------------------------------------*/
template<class T>
long FieldMap<T>::length(void) const
{
    return fields.length();
}

/*----------------------------------------------------------------------------
 * operator=
 *----------------------------------------------------------------------------*/
template<class T>
FieldMap<T>& FieldMap<T>::operator= (const FieldMap<T>& other)
{
    if(&other == this) return *this;
    fields = other.fields;
    return *this;
}

/*----------------------------------------------------------------------------
 * operator[] - rvalue
 *----------------------------------------------------------------------------*/
template <class T>
const T& FieldMap<T>::operator[](const char* key) const
{
    return *fields[key].field;
}

/*----------------------------------------------------------------------------
 * toOpenApi
 *      components:
 *       schemas:
 *         <object name>:
 *           type: object                       <---- from here
 *           description: <description>
 *           properties:                        <---- to here
 *             <field name>:
 *               type: object | string | number | integer | boolean | array
 *               description: <description>
 *               default: <value>
 *             <field>:
 *               type: array
 *               description: <description>
 *               items:
 *                 type: <field type>
 *----------------------------------------------------------------------------*/
template <class T>
string FieldMap<T>::toOpenApi (const char* description) const
{
    if(this->encoding & Field::NESTED_OBJECT)
    {
        T object;
        string additional_properities = object.toOpenApi(NULL);
        string str = FString("{\"type\": \"object\", \"description\": \"%s\", \"additionalProperties\": %s}",
            description ? description : "none", additional_properities.c_str()).c_str();
        return str;
    }
    else
    {
        bool first = true;
        typename Dictionary<entry_t>::Iterator iter(fields);
        string desc = FString("\"description\": \"%s\",", description ? description : "").c_str();
        string str = FString("{\"type\": \"object\", %s \"properties\": {", description ? desc.c_str() : "").c_str();
        for(int i = 0; i < iter.length; i++)
        {
            const typename Dictionary<entry_t>::kv_t kv = iter[i];
            if(!(kv.value.field->encoding & Field::READ_ONLY))
            {
                str += FString("%s\"%s\": %s", first ? "" : ",", kv.key, kv.value.field->toOpenApi(kv.value.description).c_str()).c_str();
                first = false;
            }
        }
        str += "}, \"additionalProperties\": false }";
        return str;
    }
}

/*----------------------------------------------------------------------------
 * toJson
 *----------------------------------------------------------------------------*/
template <class T>
string FieldMap<T>::toJson (void) const
{
    typename Dictionary<entry_t>::Iterator iter(fields);
    string str("{");
    for(int i = 0; i < iter.length; i++)
    {
        const typename Dictionary<entry_t>::kv_t kv = iter[i];
        str += "\"";
        str += kv.key;
        str += "\":";
        str += kv.value.field->toJson();
        if(i < iter.length - 1) str += ",";
    }
    str += "}";
    return str;
}

/*----------------------------------------------------------------------------
 * toLua
 *----------------------------------------------------------------------------*/
template <class T>
int FieldMap<T>::toLua (lua_State* L) const
{
    typename Dictionary<entry_t>::Iterator iter(fields);
    lua_newtable(L);
    for(int i = 0; i < iter.length; i++)
    {
        const typename Dictionary<entry_t>::kv_t kv = iter[i];
        lua_pushstring(L, kv.key);
        kv.value.field->toLua(L);
        lua_settable(L, -3);
    }
    return 1;
}

/*----------------------------------------------------------------------------
 * fromLua
 *----------------------------------------------------------------------------*/
template <class T>
void FieldMap<T>::fromLua (lua_State* L, int index)
{
    // check read-only
    if(encoding & READ_ONLY)
    {
        return; // do not populate field
    }

    // populate map
    if(lua_istable(L, index))
    {
        if(fields.length() > 0) // prepopulated map of fields
        {
            typename Dictionary<entry_t>::Iterator iter(fields);
            for(int i = 0; i < iter.length; i++)
            {
                typename Dictionary<entry_t>::kv_t kv = iter[i];
                lua_getfield(L, index, kv.key);
                try
                {
                    kv.value.field->fromLua(L, -1);
                }
                catch (const RunTimeException& e)
                {
                    if(!lua_isnil(L, -1))
                    {
                        mlog(WARNING, "Field <%s> using default value: %s", kv.key, e.what());
                    }
                }
                lua_pop(L, 1);
            }
        }
        else // dynamically populate fields
        {
            int table_index = index < 0 ? lua_gettop(L) + index + 1 : index;
            lua_pushnil(L);
            while(lua_next(L, table_index) != 0)
            {
                entry_t entry = {NULL, NULL, true};
                try
                {
                    const char* key = LuaObject::getLuaString(L, -2);
                    entry.field = new T;

                    /* Populate the field before the map takes ownership of it: if the field
                     * rejects its value the field is deleted below, and the map must not be
                     * left holding the freed pointer */
                    convertFromLua(L, -1, *entry.field);
                    if(!fields.add(key, entry))
                    {
                        throw RunTimeException(CRITICAL, RTE_FAILURE, "failed to add entry <%s> to column fields", key);
                    }
                }
                catch(const RunTimeException& e)
                {
                    delete entry.field;
                    mlog(ERROR, "Failed to read field: %s", e.what());
                }
                lua_pop(L, 1);
            }
        }
    }
}

/******************************************************************************
 * FUNCTIONS
 ******************************************************************************/

inline string convertToJson(const FieldMap<Field>& v) {
    return v.toJson();
}

inline int convertToLua(lua_State* L, const FieldMap<Field>& v) {
    return v.toLua(L);
}

inline void convertFromLua(lua_State* L, int index, FieldMap<Field>& v) {
    v.fromLua(L, index);
}

inline uint32_t toEncoding(FieldMap<Field>& v) { (void)v; return Field::OBJECT | Field::NESTED_OBJECT; }


#endif  /* __field_map__ */
